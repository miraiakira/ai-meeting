import html
import json
from typing import Literal

from app.schemas.jobs import JobDetail

ExportFormat = Literal["txt", "timestamped", "json", "srt", "vtt", "md"]


def stamp(seconds: float, separator: str | None = None) -> str:
    millis = max(0, round(seconds * 1000))
    whole, fraction = divmod(millis, 1000)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02}:{minutes:02}:{secs:02}" + (f"{separator}{fraction:03}" if separator else "")


def render(job: JobDetail, fmt: ExportFormat) -> tuple[str, str, str]:
    segments = job.segments
    transcript = "\n".join(cue.text for cue in segments)
    if fmt == "json":
        data = {
            "id": job.id, "fileName": job.file_name, "language": job.language, "model": job.model,
            "duration": job.duration, "processingTime": job.processing_time, "text": transcript,
            "segments": [cue.model_dump() for cue in segments],
        }
        return json.dumps(data, ensure_ascii=False, indent=2) + "\n", "json", "application/json"
    if fmt == "txt":
        return transcript + "\n", "txt", "text/plain"
    if fmt == "timestamped":
        return "\n\n".join(f"[{stamp(cue.start)} - {stamp(cue.end)}]\n{cue.text}"
                           for cue in segments) + "\n", "txt", "text/plain"
    if fmt == "md":
        blocks = [f"# {html.escape(job.file_name)}", *(
            f"**{stamp(cue.start)} – {stamp(cue.end)}**\n\n{html.escape(cue.text)}"
            for cue in segments
        )]
        return "\n\n".join(blocks) + "\n", "md", "text/markdown"

    vtt = fmt == "vtt"
    separator = "." if vtt else ","
    blocks = ["WEBVTT"] if vtt else []
    for index, cue in enumerate((cue for cue in segments if cue.text.strip()), 1):
        content = "\n".join(line for line in cue.text.splitlines() if line.strip())
        if vtt:
            content = html.escape(content, quote=False)
        end = max(round(cue.end * 1000), round(cue.start * 1000) + 1) / 1000
        time_range = f"{stamp(cue.start, separator)} --> {stamp(end, separator)}"
        blocks.append(f"{index}\n{time_range}\n{content}")
    return "\n\n".join(blocks) + "\n\n", fmt, "text/vtt" if vtt else "application/x-subrip"
