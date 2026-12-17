from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from app.models.database import Job, Segment
from app.services.audio import RATE

Status = Literal["pending", "preprocessing", "running", "completed", "failed", "cancelled", "interrupted"]
ACTIVE = ("pending", "preprocessing", "running")
WORKING = ("preprocessing", "running")
RETRYABLE = ("failed", "cancelled", "interrupted", "completed")


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class CueView(CamelModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    start: float
    end: float
    text: str


class JobView(CamelModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    file_name: str
    media_format: str
    file_size: int
    created_at: datetime
    updated_at: datetime
    duration: float
    status: Status
    processing_time: float
    processed_duration: float
    progress: float
    remaining_time: float | None
    cancel_requested: bool
    audio_available: bool
    error: str | None
    language: str = "ja"
    model: str


class JobDetail(JobView):
    segments: list[CueView]


class BookmarkView(CamelModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    start: float
    end: float
    text: str
    note: str


class SavedBookmarkView(BookmarkView):
    job_id: str
    file_name: str
    duration: float
    audio_available: bool


class TranscriptDetail(JobDetail):
    bookmarks: list[BookmarkView]


class VideoView(CamelModel):
    status: Literal["idle", "preparing", "ready", "audio-only", "failed"]
    audio_offset: float = 0.0
    error: str | None = None


class EditBookmark(BaseModel):
    note: str = Field(max_length=2_000)


class CreateBookmark(EditBookmark):
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)


class ReadingToken(BaseModel):
    text: str
    kana: str | None = None


class SegmentReading(BaseModel):
    id: int
    tokens: list[ReadingToken]


class EditSegment(BaseModel):
    text: str = Field(max_length=12_000)

    @field_validator("text")
    @classmethod
    def normalize_text(cls, text: str) -> str:
        return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def job_info(job: Job) -> dict:
    elapsed = job.processing_time
    if job.started_at is not None:
        elapsed += max(0, datetime.now(UTC).timestamp() - job.started_at)
    processed = job.processed_frames / RATE
    remaining = None
    if job.status == "running" and processed > 0 and job.inference_time > 0:
        remaining = max(0, job.duration - processed) * job.inference_time / processed
    elif job.status == "completed":
        remaining = 0.0
    return {
        **{name: getattr(job, name) for name in (
            "id", "file_name", "media_format", "file_size", "created_at", "updated_at",
            "duration", "status", "cancel_requested", "error", "model",
        )},
        "processing_time": elapsed, "processed_duration": processed,
        "progress": min(1.0, processed / job.duration) if job.duration else 0.0,
        "remaining_time": remaining, "audio_available": job.total_frames > 0,
    }


def detail(job: Job, segments: list[Segment]) -> JobDetail:
    return JobDetail.model_validate({**job_info(job), "segments": segments})
