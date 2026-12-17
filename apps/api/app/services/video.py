import json
import math
import subprocess
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock

from app.models.database import Job
from app.repositories.jobs import Missing, Repository
from app.schemas.jobs import VideoView
from app.services.audio import LOCAL_INPUT, MediaError, WorkStopped, run_ffmpeg


@dataclass(frozen=True)
class VideoFile:
    path: Path
    media_type: str
    audio_offset: float


def inspect_video(path: Path) -> dict:
    try:
        result = subprocess.run([
            "ffprobe", "-v", "error", *LOCAL_INPUT, "-show_entries",
            ("stream=codec_type,codec_name,pix_fmt,profile,start_time:stream_disposition=attached_pic:"
             "format=format_name,start_time:format_tags=major_brand"), "-of", "json", str(path),
        ], capture_output=True, check=True, timeout=15)
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise MediaError("无法读取视频信息。请检查原始文件和 FFmpeg。") from None


def audio_offset(audio: dict, container: dict) -> float:
    try:
        offset = float(audio.get("start_time", 0)) - float(container.get("start_time", 0))
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, offset) if math.isfinite(offset) else 0.0


class VideoPlayback:
    def __init__(self, repo: Repository):
        self.repo = repo
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="video")
        self.tasks: dict[str, Future[VideoFile | None]] = {}
        self.lock = Lock()
        self.stop = Event()

    def prepare(self, job: Job) -> VideoView:
        with self.lock:
            task = self.tasks.get(job.id)
            if task is None or task.cancelled() or (task.done() and task.exception() is not None):
                self.tasks[job.id] = self.executor.submit(self.build, job)
        return self.status(job.id)

    def status(self, key: str) -> VideoView:
        task = self.tasks.get(key)
        if task is None:
            return VideoView(status="idle")
        if not task.done():
            return VideoView(status="preparing")
        try:
            video = task.result()
        except MediaError as exc:
            return VideoView(status="failed", error=str(exc))
        except (CancelledError, OSError, WorkStopped, Missing):
            return VideoView(status="failed", error="视频准备中断。请检查原始文件和剩余磁盘空间后重试。")
        return VideoView(status="ready", audio_offset=video.audio_offset) if video else VideoView(status="audio-only")

    def ready_file(self, key: str) -> VideoFile | None:
        task = self.tasks.get(key)
        return task.result() if task and task.done() and not task.cancelled() and task.exception() is None else None

    def forget(self, key: str) -> None:
        with self.lock:
            task = self.tasks.pop(key, None)
            if task is not None:
                task.cancel()

    def close(self) -> None:
        self.stop.set()
        self.executor.shutdown(cancel_futures=True)

    def build(self, job: Job) -> VideoFile | None:
        source = self.repo.source(job)
        cached = self.repo.video(job.id)
        if cached.is_file():
            return self.cached_file(cached)

        metadata = inspect_video(source)
        container = metadata["format"]
        streams = metadata.get("streams", [])
        videos = [s for s in streams if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")]
        if not videos:
            return None
        audio = [s for s in streams if s["codec_type"] == "audio"]
        if not audio:
            raise MediaError("视频文件中没有可播放的音轨。")
        first_video, first_audio = videos[0], audio[0]
        h264 = first_video.get("codec_name") == "h264" and first_video.get("pix_fmt") in ("yuv420p", "yuvj420p")
        aac = first_audio.get("codec_name") == "aac" and first_audio.get("profile") == "LC"
        brand = container.get("tags", {}).get("major_brand", "").strip()
        offset = audio_offset(first_audio, container)
        if len(videos) == len(audio) == 1:
            if job.extension == ".mp4" and brand in ("isom", "iso2", "mp41", "mp42", "avc1") and h264 and aac:
                return VideoFile(source, "video/mp4", offset)
            if (job.extension == ".webm" and "webm" in container.get("format_name", "")
                    and first_video.get("codec_name") in ("vp8", "vp9", "av1")
                    and first_audio.get("codec_name") in ("opus", "vorbis")):
                return VideoFile(source, "video/webm", offset)

        video_args = ["-c:v", "copy"] if h264 else [
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-vf", "scale='min(1920,iw)':'min(1080,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
            "-threads", "4",
        ]
        audio_args = ["-c:a", "copy"] if aac else ["-c:a", "aac", "-b:a", "128k"]
        with NamedTemporaryFile(dir=cached.parent, prefix=f".{job.id}.", suffix=".mp4", delete=False) as file:
            partial = Path(file.name)
        try:
            result = run_ffmpeg(source, [
                "-map", "0:V:0", "-map", "0:a:0", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1",
                *video_args, *audio_args, "-movflags", "+faststart", str(partial),
            ], lambda: self.stop.is_set() or not source.is_file())
            if result:
                raise MediaError("无法生成浏览器可播放的视频。你仍可播放转写音轨。")
            video = self.cached_file(partial)
            with self.repo.write() as session:
                self.repo.lookup(session, job.id)
                partial.replace(cached)
            return VideoFile(cached, video.media_type, video.audio_offset)
        finally:
            partial.unlink(missing_ok=True)

    @staticmethod
    def cached_file(path: Path) -> VideoFile:
        metadata = inspect_video(path)
        audio = next((stream for stream in metadata.get("streams", []) if stream["codec_type"] == "audio"), None)
        if audio is None:
            raise MediaError("无法读取播放视频的音轨。")
        return VideoFile(path, "video/mp4", audio_offset(audio, metadata["format"]))
