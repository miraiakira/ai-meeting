import json
import math
import subprocess
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

RATE = 16_000
CORE_FRAMES = 24 * RATE
CONTEXT_FRAMES = 2 * RATE
PAUSE_SEARCH_FRAMES = 2 * RATE
PAUSE_STEP_FRAMES = RATE // 50
PAUSE_HALF_FRAMES = 3 * RATE // 50
MAX_PAUSE_RMS = 650
EXTENSIONS = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".mp4", ".mov", ".webm"}
CONTAINERS = "mp3,mov,mp4,m4a,3gp,3g2,mj2,wav,aac,flac,matroska,webm"
LOCAL_INPUT = ["-protocol_whitelist", "file", "-format_whitelist", CONTAINERS]
FORMATS = {
    "mp3": "MP3", "mov": "MP4 / MOV", "wav": "WAV", "aac": "AAC",
    "flac": "FLAC", "matroska": "WebM / Matroska",
}


class MediaError(RuntimeError):
    pass


class WorkStopped(Exception):
    pass


@dataclass(frozen=True)
class Media:
    duration: float
    format: str


def probe(path: Path) -> Media:
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", *LOCAL_INPUT, "-select_streams", "a:0",
             "-show_entries", "stream=duration:format=duration,format_name,format_tags=major_brand",
             "-of", "json", str(path)],
            capture_output=True, check=True, timeout=30,
        )
        result = json.loads(proc.stdout)
        stream = result["streams"][0]
        container = result["format"]
        name = container["format_name"].split(",")[0]
        brand = container.get("tags", {}).get("major_brand", "").strip()
        label = {"M4A": "M4A", "qt": "MOV"}.get(brand, FORMATS[name]) if name == "mov" else FORMATS[name]
        for value in (stream.get("duration"), container.get("duration")):
            try:
                duration = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(duration) and duration > 0:
                return Media(duration, label)
    except FileNotFoundError:
        raise MediaError("找不到 FFprobe。请运行 brew install ffmpeg。") from None
    except (subprocess.SubprocessError, ValueError, KeyError, IndexError):
        pass
    raise MediaError("无法识别媒体或读取音轨时长。请选择受支持且包含音轨的文件。")


def run_ffmpeg(source: Path, arguments: list[str], stop: Callable[[], bool]) -> int:
    try:
        with subprocess.Popen(
            ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *LOCAL_INPUT,
             "-i", str(source), *arguments],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                while True:
                    if stop():
                        raise WorkStopped()
                    try:
                        return proc.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    except FileNotFoundError:
        raise MediaError("找不到 FFmpeg。请运行 brew install ffmpeg。") from None


def normalize(source: Path, output: Path, max_seconds: float, stop: Callable[[], bool]) -> int:
    code = run_ffmpeg(source, [
        "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1", "-ac", "1", "-ar", str(RATE),
        "-c:a", "pcm_s16le", "-t", str(max_seconds + 1), "-f", "wav", str(output),
    ], stop)
    if code:
        raise MediaError("无法转换音轨。请检查媒体文件和剩余磁盘空间。")
    frames = wav_frames(output)
    if frames > round(max_seconds * RATE):
        raise MediaError("实际解码的音轨超过时长上限。")
    return frames


def wav_frames(path: Path) -> int:
    try:
        with wave.open(str(path), "rb") as audio:
            properties = (audio.getframerate(), audio.getnchannels(), audio.getsampwidth())
            if properties == (RATE, 1, 2) and audio.getnframes() > 0:
                return audio.getnframes()
    except (OSError, wave.Error, EOFError):
        pass
    raise MediaError("转换后的音轨为空或格式无效。")


@dataclass(frozen=True)
class Chunk:
    start: int
    end: int
    read_start: int
    read_end: int

    @property
    def offset(self) -> float:
        return self.read_start / RATE


def next_chunk(start: int, total: int, path: Path | None = None) -> Chunk:
    end = min(start + CORE_FRAMES, total)
    if path is not None and end + PAUSE_HALF_FRAMES < total:
        end = pause_boundary(path, end, total)
    return Chunk(start, end, max(0, start - CONTEXT_FRAMES), min(total, end + CONTEXT_FRAMES))


def pause_boundary(path: Path, nominal: int, total: int) -> int:
    first = nominal - PAUSE_SEARCH_FRAMES
    last = min(nominal + PAUSE_SEARCH_FRAMES, total - PAUSE_HALF_FRAMES - 1)
    # PCM is little-endian and the inference worker runs on Apple Silicon.
    with wave.open(str(path), "rb") as audio:
        audio.setpos(first - PAUSE_HALF_FRAMES)
        frames = audio.readframes(last - first + 2 * PAUSE_HALF_FRAMES)
    if len(frames) != 2 * (last - first + 2 * PAUSE_HALF_FRAMES):
        raise MediaError("播放音轨不完整。")
    samples = memoryview(frames).cast("h")
    width = 2 * PAUSE_HALF_FRAMES
    powers = {}
    # A 120 ms window rejects brief dips within a Japanese syllable.
    for offset in range(0, last - first + 1, PAUSE_STEP_FRAMES):
        powers[first + offset] = sum(sample * sample for sample in samples[offset:offset + width])
    candidate = min(powers, key=lambda frame: (
        powers[frame] * (1 + abs(frame - nominal) / PAUSE_SEARCH_FRAMES), abs(frame - nominal),
    ))
    quiet_enough = powers[candidate] <= MAX_PAUSE_RMS**2 * width
    much_quieter = powers[candidate] * 4 < powers[nominal]
    return candidate if quiet_enough and much_quieter else nominal


def read_chunk(path: Path, chunk: Chunk) -> bytes:
    with wave.open(str(path), "rb") as audio:
        audio.setpos(chunk.read_start)
        pcm = audio.readframes(chunk.read_end - chunk.read_start)
    if len(pcm) != 2 * (chunk.read_end - chunk.read_start):
        raise MediaError("播放音轨不完整。")
    return pcm
