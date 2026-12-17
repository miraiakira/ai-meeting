from sqlalchemy import JSON, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import MODEL

RubySpan = tuple[int, int, str]

class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "transcriptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    file_name: Mapped[str] = mapped_column(Text)
    extension: Mapped[str] = mapped_column(String(6))
    media_format: Mapped[str] = mapped_column(String(24))
    file_size: Mapped[int] = mapped_column(Integer)
    vocabulary: Mapped[str] = mapped_column(Text, default="", server_default="")
    model: Mapped[str] = mapped_column(String(40), default=MODEL, server_default=MODEL)
    duration: Mapped[float] = mapped_column(Float)
    created_at: Mapped[float] = mapped_column(Float, index=True)
    updated_at: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    started_at: Mapped[float | None] = mapped_column(Float, default=None)
    processing_time: Mapped[float] = mapped_column(Float, default=0)
    inference_time: Mapped[float] = mapped_column(Float, default=0)
    processed_frames: Mapped[int] = mapped_column(Integer, default=0)
    total_frames: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text, default=None)


class Segment(Base):
    __tablename__ = "segments"

    job_id: Mapped[str] = mapped_column(
        ForeignKey("transcriptions.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)
    ruby: Mapped[list[RubySpan]] = mapped_column(JSON, default=list, server_default="[]")


class Bookmark(Base):
    __tablename__ = "bookmarks"
    __table_args__ = (UniqueConstraint("job_id", "start", "end"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("transcriptions.id", ondelete="CASCADE"))
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, index=True)


class ModelState(Base):
    __tablename__ = "model_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    loaded: Mapped[bool] = mapped_column(default=False)
    operation: Mapped[str | None] = mapped_column(String(12), default=None)
    running: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    verified_at: Mapped[float | None] = mapped_column(Float, default=None)
