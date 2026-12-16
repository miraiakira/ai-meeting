import math
import re
from collections.abc import Iterable
from importlib import import_module
from pathlib import Path
from typing import Any, Protocol

from app.core.config import supports_mlx
from app.models.database import RubySpan
from app.services.audio import RATE
from app.services.model_manager import ruby_assets, verify
from app.services.readings import KANJI, KATAKANA_TO_HIRAGANA
from app.services.transcription import TranscriptionProvider, compact

ANNOTATION = re.compile(rf"({KANJI.pattern}+)\[([ぁ-ゖゝゞァ-ヶヽヾー]+)\]")
SENTENCE_END = re.compile(r"[。！？!?\n]")


class AlignmentError(RuntimeError):
    pass


class AlignedWord(Protocol):
    text: str
    start_time: float
    end_time: float


def split_readings(value: str) -> tuple[str, tuple[RubySpan, ...]]:
    value = value.strip()
    pieces: list[str] = []
    spans: list[RubySpan] = []
    previous = 0
    offset = 0
    for match in ANNOTATION.finditer(value):
        surface, kana = match.groups()
        pieces.append(value[previous:match.end(1)])
        offset += match.end(1) - previous
        spans.append((offset - len(surface), offset, kana.translate(KATAKANA_TO_HIRAGANA)))
        previous = match.end()
    pieces.append(value[previous:])
    return "".join(pieces), tuple(spans)


def aligned_cues(
    text: str, ruby: tuple[RubySpan, ...], alignment: Iterable[AlignedWord], duration: float,
) -> list[dict]:
    normalized, positions = compact(text)
    words: list[dict] = []
    offsets: list[int] = []
    cursor = 0
    for item in alignment:
        token, _ = compact(item.text)
        if not token:
            continue
        if not normalized.startswith(token, cursor):
            raise AlignmentError("Ruby-ASR 无法把这段文字与录音对齐。")
        offsets.append(positions[cursor] if cursor else 0)
        cursor += len(token)
        start = min(duration, max(0.0, item.start_time))
        end = min(duration, max(start, item.end_time))
        if not (math.isfinite(item.start_time) and math.isfinite(item.end_time)):
            raise AlignmentError("Ruby-ASR 返回了无效的时间点。")
        words.append({"start": start, "end": end})
    if cursor != len(normalized) or not words:
        raise AlignmentError("Ruby-ASR 没有返回完整的时间对齐结果。")
    offsets.append(len(text))

    cues: list[dict] = []
    first = 0
    for index, word in enumerate(words):
        offset, following = offsets[index:index + 2]
        beginning = offsets[first]
        word.update(word=text[offset:following], offset=offset - beginning)
        last = index == len(words) - 1
        end = word["end"]
        start = words[first]["start"]
        split = last or SENTENCE_END.search(word["word"]) or (
            (end - start >= 11 or following - beginning >= 48)
            and not any(left < following < right for left, right, _ in ruby)
        )
        if split and end > start:
            cues.append({
                "text": text[beginning:following], "start": start, "end": end,
                "words": words[first:index + 1], "ruby": tuple(
                    (left - beginning, right - beginning, kana)
                    for left, right, kana in ruby if beginning <= left < right <= following
                ),
            })
            first = index + 1
    if first < len(words):
        if not cues:
            raise AlignmentError("Ruby-ASR 没有找到有效的语音时间段。")
        # A zero-length ending can share the previous cue's final timestamp.
        previous = cues[-1]
        beginning = offsets[first] - len(previous["text"])
        previous["text"] = text[beginning:]
        for index in range(first, len(words)):
            words[index]["offset"] = offsets[index] - beginning
        previous["words"].extend(words[first:])
        previous["ruby"] = tuple(
            (left - beginning, right - beginning, kana) for left, right, kana in ruby if left >= beginning
        )
    return cues


class RubyAsrProvider(TranscriptionProvider):
    def __init__(self, models: Path) -> None:
        self.models = models
        self.engine: Any = None
        self.aligner: Any = None
        self.mx: Any = None

    def load(self) -> None:
        if not supports_mlx():
            raise RuntimeError("Ruby-ASR 需要运行在 Apple Silicon macOS 上。")
        (ruby, ruby_asset), (aligner, aligner_asset) = ruby_assets(self.models)
        verify(ruby, ruby_asset)
        verify(aligner, aligner_asset)
        self.mx = import_module("mlx.core")
        load = import_module("mlx_audio.stt.utils").load
        try:
            self.engine = load(ruby / "verbatim", strict=True)
            self.aligner = load(aligner, strict=True)
            self.mx.eval(self.engine.parameters(), self.aligner.parameters())
        except Exception:
            self.unload()
            raise

    def unload(self) -> None:
        if self.mx is not None:
            self.mx.synchronize()
            self.engine = self.aligner = None
            self.mx.clear_cache()
            self.mx = None

    def transcribe(self, pcm: bytes, *, align_words: bool, prompt: str | None = None) -> list[dict]:
        if not any(pcm):
            return []
        import numpy as np

        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        result = self.engine.generate(
            audio, temperature=0.0, max_tokens=1024, verbose=False,
            hotwords=[prompt] if prompt else None,
        )
        text, ruby = split_readings(result.text)
        if not compact(text)[0]:
            return []
        alignment = self.aligner.generate(audio, text=text, language="Japanese")
        return aligned_cues(text, ruby, alignment, len(audio) / RATE)
