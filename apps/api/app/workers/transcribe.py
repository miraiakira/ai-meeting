import fcntl
import logging
import signal
import threading
import time

from app.core.config import MODEL, RUBY_MODEL, Settings
from app.repositories.jobs import Conflict, Repository
from app.schemas.jobs import WORKING
from app.services import model_manager
from app.services.audio import (
    CORE_FRAMES,
    RATE,
    MediaError,
    WorkStopped,
    next_chunk,
    normalize,
    read_chunk,
    wav_frames,
)
from app.services.ruby_asr import AlignmentError, RubyAsrProvider
from app.services.transcription import (
    MlxWhisperProvider,
    TranscriptionProvider,
    Vocabulary,
    merge_boundary,
    place_cues,
    stabilize_cues,
)

log = logging.getLogger("kotoba.worker")


class Worker:
    def __init__(self, repo: Repository, provider: TranscriptionProvider):
        self.repo = repo
        self.providers = {
            MODEL: provider, RUBY_MODEL: RubyAsrProvider(repo.settings.data / "models"),
        }
        self.stop = threading.Event()
        self.loaded: str | None = None

    def unload(self) -> None:
        if self.loaded is not None:
            self.providers[self.loaded].unload()
            self.loaded = None
            self.repo.model_loaded(False)

    def ensure_loaded(self, model: str = MODEL) -> TranscriptionProvider:
        provider = self.providers[model]
        if self.loaded != model:
            self.unload()
            provider.load()
            self.loaded = model
            self.repo.model_loaded(model == MODEL)
        return provider

    def model_operation(self, action: str) -> None:
        error = None
        verified = False
        try:
            if action == "download":
                model_manager.download(self.repo.settings.model_path)
                verified = True
            elif action == "ruby-dl":
                for path, asset in model_manager.ruby_assets(self.repo.settings.data / "models"):
                    model_manager.download(path, asset)
            elif action == "check":
                model_manager.verify(self.repo.settings.model_path, full=True)
                verified = True
            elif action == "load":
                self.ensure_loaded()
            elif action == "unload" and self.loaded == MODEL:
                self.unload()
        except Exception as exc:  # noqa: BLE001 - persist failure and keep the worker available
            error = str(exc) if type(exc) is RuntimeError else f"模型操作失败（{type(exc).__name__}）。"
        self.repo.finish_model(loaded=self.loaded == MODEL, error=error, verified=verified)

    def process(self, key: str) -> None:
        repo = self.repo
        job = repo.get(key)
        wav = repo.audio(key)
        partial = repo.partial(key)
        max_seconds = repo.settings.max_duration_hours * 3600
        last_cancel_poll = 0.0

        def interrupted(*, force: bool = False) -> bool:
            nonlocal last_cancel_poll
            if self.stop.is_set():
                return True
            now = time.monotonic()
            if force or now - last_cancel_poll > 0.35:
                last_cancel_poll = now
                return repo.get(key).cancel_requested
            return False

        try:
            if interrupted(force=True):
                raise WorkStopped()
            if wav.exists():
                frames = wav_frames(wav)
            else:
                frames = normalize(repo.source(job), partial, max_seconds, interrupted)
                partial.replace(wav)
            repo.prepared(key, frames)
            if interrupted(force=True):
                raise WorkStopped()
            provider = self.ensure_loaded(job.model)
            vocabulary = Vocabulary(job.vocabulary)
            start = job.processed_frames
            while start < frames:
                if interrupted(force=True):
                    raise WorkStopped()
                chunk = next_chunk(start, frames, wav)
                start_time = time.monotonic()
                raw = provider.transcribe(
                    read_chunk(wav, chunk), align_words=frames > CORE_FRAMES, prompt=vocabulary.prompt,
                )
                elapsed = time.monotonic() - start_time
                if self.stop.is_set():
                    raise WorkStopped()
                previous = repo.tail(key) if start else []
                cues = vocabulary.correct(place_cues(raw, chunk, frames))
                cues = merge_boundary(previous, cues, start / RATE)
                cues = stabilize_cues(cues, previous)
                if not repo.checkpoint(key, start, chunk.end, cues, elapsed):
                    return
                start = chunk.end
        except WorkStopped:
            repo.finish(key, "interrupted" if self.stop.is_set() else "cancelled")
        except (MediaError, Conflict, AlignmentError) as exc:
            repo.finish(key, "failed", str(exc))
        except Exception as exc:  # noqa: BLE001 - require every claimed job to reach a terminal state
            log.error("任务 %s 失败（%s）", key, type(exc).__name__)
            reason = "推理失败。请检查模型和本机可用内存后重试。"
            if self.loaded != job.model:
                reason = "模型加载失败。请在模型管理中检查或下载模型后重试。"
            repo.finish(key, "failed", reason)
        finally:
            partial.unlink(missing_ok=True)

    def run(self) -> None:
        self.repo.recover()
        try:
            while not self.stop.is_set():
                action = self.repo.claim_model()
                if action:
                    self.model_operation(action)
                    continue
                job = self.repo.claim()
                if job is not None and job.status in WORKING:
                    self.process(job.id)
                else:
                    self.stop.wait(0.55)
        finally:
            self.unload()
            self.repo.model_loaded(False)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = Settings()
    settings.initialize()
    with (settings.data / "database/worker.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("此数据目录已有转写 Worker。") from None
        repo = Repository(settings)
        repo.initialize()
        worker = Worker(repo, MlxWhisperProvider(settings.model_path))
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: worker.stop.set())
        log.info("本地转写 Worker 已启动")
        worker.run()


if __name__ == "__main__":
    main()
