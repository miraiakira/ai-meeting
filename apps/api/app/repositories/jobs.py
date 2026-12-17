import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from sqlalchemy import URL, create_engine, delete, event, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import MODEL, Settings
from app.models.database import Base, Bookmark, Job, ModelState, Segment
from app.schemas.jobs import ACTIVE, RETRYABLE, WORKING, CreateBookmark
from app.services.audio import RATE
from app.services.transcription import Cue


class Missing(Exception):
    pass


class Conflict(Exception):
    pass


class Repository:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.engine = create_engine(
            URL.create("sqlite", database=str(settings.data / "database/local.sqlite3")),
            connect_args={"timeout": 15, "check_same_thread": False},
        )

        @event.listens_for(self.engine, "connect")
        def sqlite_config(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    def initialize(self) -> None:
        self.settings.initialize()
        with self.engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        # Serialize schema initialization when the API and worker start together.
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            Base.metadata.create_all(conn)
            columns = {column[1] for column in conn.exec_driver_sql("PRAGMA table_info(transcriptions)")}
            if "vocabulary" not in columns:
                conn.exec_driver_sql("ALTER TABLE transcriptions ADD COLUMN vocabulary TEXT NOT NULL DEFAULT ''")
            if "model" not in columns:
                conn.exec_driver_sql(f"ALTER TABLE transcriptions ADD COLUMN model TEXT NOT NULL DEFAULT '{MODEL}'")
            if "ruby" not in {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(segments)")}:
                conn.exec_driver_sql("ALTER TABLE segments ADD COLUMN ruby JSON NOT NULL DEFAULT '[]'")
        with self.write() as session:
            if session.get(ModelState, 1) is None:
                session.add(ModelState(id=1))

    @contextmanager
    def write(self) -> Iterator[Session]:
        with self.sessions.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            yield session

    def source(self, job: Job) -> Path:
        return self.settings.data / "uploads" / (job.id + job.extension)

    def audio(self, key: str) -> Path:
        return self.settings.data / "results" / (key + ".wav")

    def video(self, key: str) -> Path:
        return self.settings.data / "results" / (key + ".mp4")

    def partial(self, key: str) -> Path:
        return self.settings.data / "temp" / (key + ".wav.part")

    def add(self, job: Job) -> None:
        with self.write() as session:
            session.add(job)

    @staticmethod
    def lookup(session: Session, key: str) -> Job:
        job = session.get(Job, key)
        if job is None:
            raise Missing()
        return job

    def get(self, key: str) -> Job:
        with self.sessions() as session:
            return self.lookup(session, key)

    def search(self, query: str, limit: int, offset: int) -> list[Job]:
        with self.sessions() as session:
            stmt = select(Job).order_by(Job.created_at.desc(), Job.id).limit(limit).offset(offset)
            if query:
                stmt = stmt.where(Job.file_name.icontains(query, autoescape=True))
            return list(session.scalars(stmt))

    def details(self, key: str) -> tuple[Job, list[Segment]]:
        with self.sessions() as session:
            # Keep the row and transcript on the same SQLite read snapshot.
            session.execute(text("BEGIN"))
            job = self.lookup(session, key)
            segments = list(session.scalars(select(Segment).where(Segment.job_id == key).order_by(Segment.id)))
            return job, segments

    def job_bookmarks(self, key: str) -> list[Bookmark]:
        with self.sessions() as session:
            return list(session.scalars(select(Bookmark).where(Bookmark.job_id == key)))

    def bookmarks(self) -> list[tuple[Bookmark, Job]]:
        with self.sessions() as session:
            stmt = select(Bookmark, Job).join(Job).order_by(Bookmark.created_at.desc(), Bookmark.id)
            return list(session.execute(stmt).tuples())

    @staticmethod
    def bookmark_at(session: Session, segment: Segment) -> Bookmark | None:
        return session.scalar(select(Bookmark).where(
            Bookmark.job_id == segment.job_id, Bookmark.start == segment.start, Bookmark.end == segment.end,
        ))

    def add_bookmark(self, key: str, segment_id: int, payload: CreateBookmark) -> Bookmark:
        with self.write() as session:
            segment = session.get(Segment, (key, segment_id))
            if segment is None:
                raise Missing()
            if (segment.start, segment.end) != (payload.start, payload.end):
                raise Conflict("片段的时间已改变，请刷新逐字稿再收藏。")
            bookmark = self.bookmark_at(session, segment)
            if bookmark is None:
                bookmark = Bookmark(id=str(uuid4()), job_id=key, start=segment.start, end=segment.end,
                                    text=segment.text, note=payload.note.strip(), created_at=time.time())
                session.add(bookmark)
            return bookmark

    def edit_bookmark(self, key: str, note: str) -> Bookmark:
        with self.write() as session:
            bookmark = session.get(Bookmark, key)
            if bookmark is None:
                raise Missing()
            bookmark.note = note.strip()
            return bookmark

    def remove_bookmark(self, key: str) -> None:
        with self.write() as session:
            session.execute(delete(Bookmark).where(Bookmark.id == key))

    def recover(self) -> None:
        with self.write() as session:
            for job in session.scalars(select(Job).where(Job.status.in_(WORKING))):
                self.finish_row(job, "cancelled" if job.cancel_requested else "interrupted",
                                now=job.updated_at)
            model = session.get_one(ModelState, 1)
            model.loaded = False
            if model.running:
                model.operation = None
                model.running = False
                model.error = "模型操作已中断，请重试。"
        for path in (self.settings.data / "temp").glob("*.wav.part"):
            path.unlink(missing_ok=True)

    def claim(self) -> Job | None:
        with self.write() as session:
            job = session.scalar(select(Job).where(Job.status == "pending")
                                 .order_by(Job.created_at, Job.id).limit(1))
            if job is not None:
                job.status = "preprocessing"
                job.started_at = job.updated_at = time.time()
            return job

    def prepared(self, key: str, frames: int) -> None:
        with self.write() as session:
            job = self.lookup(session, key)
            if job.total_frames and job.total_frames != frames and job.processed_frames:
                raise Conflict("重新解码后的音轨与已有进度不符，请删除记录并重新导入。")
            job.total_frames = frames
            job.duration = frames / RATE
            job.status = "running"
            job.updated_at = time.time()

    def tail(self, key: str) -> list[Cue]:
        with self.sessions() as session:
            tail = list(session.scalars(select(Segment).where(Segment.job_id == key)
                                        .order_by(Segment.id.desc()).limit(8)))
            return [Cue(row.start, row.end, row.text) for row in reversed(tail)]

    def checkpoint(self, key: str, start: int, end: int, cues: list[Cue], elapsed: float) -> bool:
        with self.write() as session:
            job = self.lookup(session, key)
            if job.cancel_requested:
                self.finish_row(job, "cancelled")
                return False
            if job.processed_frames != start or job.status != "running":
                raise Conflict("任务进度已改变。")
            last = session.scalar(select(Segment.id).where(Segment.job_id == key)
                                  .order_by(Segment.id.desc()).limit(1)) or 0
            for index, cue in enumerate(cues, last + 1):
                session.add(Segment(job_id=key, id=index, start=cue.start, end=cue.end,
                                    text=cue.text, ruby=list(cue.ruby)))
            job.processed_frames = end
            job.inference_time += elapsed
            job.updated_at = time.time()
            if end == job.total_frames:
                self.finish_row(job, "completed")
            return True

    @staticmethod
    def finish_row(job: Job, status: str, error: str | None = None, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if job.started_at is not None:
            job.processing_time += max(0, now - job.started_at)
        job.started_at = None
        job.updated_at = now
        job.status = status
        job.error = error
        job.cancel_requested = False

    def finish(self, key: str, status: str, error: str | None = None) -> None:
        with self.write() as session:
            job = self.lookup(session, key)
            self.finish_row(job, "cancelled" if job.cancel_requested else status,
                            None if job.cancel_requested else error)

    def cancel(self, key: str) -> Job:
        with self.write() as session:
            job = self.lookup(session, key)
            if job.status == "pending":
                self.finish_row(job, "cancelled")
            elif job.status in WORKING:
                job.cancel_requested = True
                job.updated_at = time.time()
            elif job.status != "cancelled":
                raise Conflict("当前状态无法取消。")
            return job

    def retry(self, key: str) -> Job:
        with self.write() as session:
            job = self.lookup(session, key)
            if job.status not in RETRYABLE:
                raise Conflict("当前状态无法重新转写。")
            if job.status == "completed":
                session.execute(delete(Segment).where(Segment.job_id == key))
                job.processed_frames = 0
                job.processing_time = job.inference_time = 0
            self.finish_row(job, "pending")
            return job

    def edit(self, key: str, segment_id: int, content: str) -> Segment:
        with self.write() as session:
            job = self.lookup(session, key)
            if job.status != "completed":
                raise Conflict("转写完成后才能修改。")
            segment = session.get(Segment, (key, segment_id))
            if segment is None:
                raise Missing()
            if segment.text != content:
                segment.text = content
                segment.ruby = []
                bookmark = self.bookmark_at(session, segment)
                if bookmark is not None:
                    bookmark.text = content
            job.updated_at = time.time()
            return segment

    def remove(self, key: str) -> None:
        with self.write() as session:
            job = self.lookup(session, key)
            if job.status in ACTIVE:
                raise Conflict("请先取消任务并等待停止。")
            for path in (self.audio(key), self.video(key), self.partial(key), self.source(job)):
                path.unlink(missing_ok=True)
            session.delete(job)

    def model(self) -> ModelState:
        with self.sessions() as session:
            return session.get_one(ModelState, 1)

    def queue_model(self, operation: str) -> None:
        with self.write() as session:
            state = session.get_one(ModelState, 1)
            if state.operation:
                raise Conflict("已有模型操作正在进行。")
            state.operation = operation
            state.error = None

    def claim_model(self) -> str | None:
        with self.write() as session:
            state = session.get_one(ModelState, 1)
            if state.operation:
                state.running = True
            return state.operation

    def finish_model(self, *, loaded: bool, error: str | None = None, verified: bool = False) -> None:
        with self.write() as session:
            state = session.get_one(ModelState, 1)
            state.loaded = loaded
            state.running = False
            state.operation = None
            state.error = error
            if verified:
                state.verified_at = time.time()

    def model_loaded(self, loaded: bool) -> None:
        with self.write() as session:
            session.get_one(ModelState, 1).loaded = loaded
