import asyncio
import fcntl
import time
from collections.abc import AsyncIterator
from pathlib import PurePath
from typing import Annotated
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from sudachipy.errors import SudachiError

from app.core.config import DEFAULT_MODEL, RUBY_MODEL, ModelName, local_environment, supports_mlx
from app.models.database import Job
from app.repositories.jobs import Conflict, Missing, Repository
from app.schemas.jobs import (
    ACTIVE,
    CueView,
    EditSegment,
    JobDetail,
    JobView,
    SegmentReading,
    detail,
    job_info,
)
from app.services.audio import EXTENSIONS, MediaError, probe
from app.services.export import ExportFormat, render
from app.services.model_manager import model_info, ruby_info, ruby_ready
from app.services.readings import annotated_tokens, reading_tokenizer
from app.services.transcription import MAX_VOCABULARY_CHARS, Vocabulary


def worker_online(repo: Repository) -> bool:
    try:
        with (repo.settings.data / "database/worker.lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def router(repo: Repository) -> APIRouter:
    routes = APIRouter(prefix="/api")

    @routes.get("/health")
    def health() -> dict:
        return {"status": "ok", "workerOnline": worker_online(repo)}

    @routes.get("/system/info")
    def system() -> dict:
        return {
            **local_environment(repo.settings.data), "workerOnline": worker_online(repo),
            "maxUploadBytes": repo.settings.max_upload_bytes,
            "maxDurationHours": repo.settings.max_duration_hours,
        }

    @routes.get("/models")
    def models() -> dict:
        state = repo.model()
        data = model_info(repo.settings.model_path)
        online = worker_online(repo)
        return {
            **data, "ruby": ruby_info(repo.settings.data / "models"), "defaultModel": DEFAULT_MODEL,
            "loaded": online and state.loaded, "operation": state.operation,
            "operationRunning": online and state.running, "operationError": state.error,
            "verifiedAt": state.verified_at, "workerOnline": online,
            "mlxSupported": supports_mlx(),
        }

    def model_action(action: str) -> Response:
        if not worker_online(repo):
            raise HTTPException(503, "本地 Worker 未运行。")
        if action in ("load", "ruby-dl") and not supports_mlx():
            raise HTTPException(409, "MLX 需要 Apple Silicon macOS。")
        repo.queue_model(action)
        return Response(status_code=202)

    @routes.post("/models/download", status_code=202)
    def download_model() -> Response:
        return model_action("download")

    @routes.post("/models/ruby/download", status_code=202)
    def download_ruby() -> Response:
        return model_action("ruby-dl")

    @routes.post("/models/check", status_code=202)
    def check_model() -> Response:
        return model_action("check")

    @routes.post("/models/load", status_code=202)
    def load_model() -> Response:
        return model_action("load")

    @routes.post("/models/unload", status_code=202)
    def unload_model() -> Response:
        return model_action("unload")

    @routes.get("/transcriptions", response_model=list[JobView])
    def jobs(q: str = Query("", max_length=255), limit: int = Query(50, ge=1, le=100),
             offset: int = Query(0, ge=0)) -> list[dict]:
        return [job_info(job) for job in repo.search(q.strip(), limit, offset)]

    @routes.post("/transcriptions", response_model=JobView, status_code=201)
    def import_audio(
        file: Annotated[UploadFile, File()],
        vocabulary: Annotated[str, Form(max_length=MAX_VOCABULARY_CHARS)] = "",
        model: Annotated[ModelName, Form()] = DEFAULT_MODEL,
    ) -> dict:
        name = PurePath((file.filename or "").replace("\\", "/")).name
        extension = PurePath(name).suffix.lower()
        if extension not in EXTENSIONS:
            raise HTTPException(415, "请选择 MP3、M4A、WAV、AAC、FLAC、MP4、MOV 或 WebM 文件。")
        if len(name) > 255 or any(ord(char) < 32 for char in name):
            raise HTTPException(422, "文件名过长或包含无效字符。")
        if not file.size or file.size > repo.settings.max_upload_bytes:
            raise HTTPException(413, "文件为空或超过上传大小上限。")
        if model == RUBY_MODEL and not ruby_ready(repo.settings.data / "models"):
            raise HTTPException(409, "请在模型管理中下载 Ruby-ASR 及时间对齐模型。")
        try:
            Vocabulary(vocabulary)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        now = time.time()
        job = Job(id=str(uuid4()), file_name=name, extension=extension, vocabulary=vocabulary, model=model,
                  created_at=now, updated_at=now)
        path = repo.source(job)
        staging = repo.settings.data / "temp" / f"{job.id}.upload.part"
        try:
            with staging.open("xb") as out:
                while block := file.file.read(1024 * 1024):
                    out.write(block)
            media = probe(staging)
            if media.duration > repo.settings.max_duration_hours * 3600:
                raise HTTPException(413, f"音频时长超过 {repo.settings.max_duration_hours:g} 小时。")
            job.duration = media.duration
            job.media_format = media.format
            job.file_size = file.size
            staging.replace(path)
            try:
                repo.add(job)
            except Exception:
                path.unlink(missing_ok=True)
                raise
        except MediaError as exc:
            raise HTTPException(422, str(exc)) from None
        except OSError:
            raise HTTPException(507, "无法保存文件，请检查本地数据目录和磁盘空间。") from None
        finally:
            staging.unlink(missing_ok=True)
        return job_info(job)

    @routes.get("/transcriptions/{key}", response_model=JobDetail)
    def transcription(key: UUID) -> JobDetail:
        return detail(*repo.details(str(key)))

    @routes.get("/transcriptions/{key}/readings", response_model=list[SegmentReading])
    def transcription_readings(key: UUID) -> list[SegmentReading]:
        _, segments = repo.details(str(key))
        if not segments:
            return []
        try:
            tokenizer = reading_tokenizer()
        except (OSError, SudachiError):
            raise HTTPException(503, "本机日语词典暂不可用。请运行 pnpm run setup 后重启。") from None
        return [
            SegmentReading(id=segment.id, tokens=annotated_tokens(segment.text, tokenizer, segment.ruby))
            for segment in segments
        ]

    @routes.delete("/transcriptions/{key}", status_code=204)
    def delete_job(key: UUID) -> Response:
        try:
            repo.remove(str(key))
        except OSError:
            raise HTTPException(507, "无法删除本地文件，请检查数据目录的权限。") from None
        return Response(status_code=204)

    @routes.post("/transcriptions/{key}/cancel", response_model=JobView)
    def cancel_job(key: UUID) -> dict:
        return job_info(repo.cancel(str(key)))

    @routes.post("/transcriptions/{key}/retry", response_model=JobView)
    def retry_job(key: UUID) -> dict:
        return job_info(repo.retry(str(key)))

    @routes.patch("/transcriptions/{key}/segments/{segment_id}", response_model=CueView)
    def edit_segment(key: UUID, segment_id: int, payload: EditSegment) -> CueView:
        return CueView.model_validate(repo.edit(str(key), segment_id, payload.text))

    @routes.get("/transcriptions/{key}/events")
    async def events(key: UUID, request: Request) -> StreamingResponse:
        job = await run_in_threadpool(repo.get, str(key))

        async def stream(current: Job) -> AsyncIterator[str]:
            while not await request.is_disconnected():
                payload = JobView.model_validate(job_info(current))
                yield f"event: progress\ndata: {payload.model_dump_json(by_alias=True)}\n\n"
                if current.status not in ACTIVE:
                    break
                await asyncio.sleep(0.8)
                try:
                    current = await run_in_threadpool(repo.get, str(key))
                except Missing:
                    return

        return StreamingResponse(stream(job), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})

    @routes.api_route("/transcriptions/{key}/audio", methods=["GET", "HEAD"])
    def playback(key: UUID) -> FileResponse:
        job = repo.get(str(key))
        audio = repo.audio(job.id)
        if not audio.is_file():
            raise HTTPException(404, "播放音轨尚未生成。")
        return FileResponse(audio, media_type="audio/wav")

    @routes.get("/transcriptions/{key}/export")
    def export(key: UUID, format: ExportFormat = "txt") -> Response:
        job = detail(*repo.details(str(key)))
        if job.status != "completed":
            raise Conflict("转写完成后才能导出。")
        content, extension, media_type = render(job, format)
        stem = PurePath(job.file_name).stem
        if format == "timestamped":
            stem += "-时间戳"
        filename = quote(f"{stem}.{extension}", safe="")
        return Response(content, media_type=media_type,
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"})

    return routes
