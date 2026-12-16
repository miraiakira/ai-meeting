import math
import re
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from importlib import import_module
from pathlib import Path
from typing import Any

from app.core.config import supports_mlx
from app.models.database import RubySpan
from app.services.audio import RATE, Chunk
from app.services.model_manager import verify

MAX_VOCABULARY_CHARS = 200


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str
    ruby: tuple[RubySpan, ...] = ()

    def slice_text(self, start: int, end: int) -> "Cue":
        return replace(self, text=self.text[start:end], ruby=tuple(
            (left - start, right - start, kana)
            for left, right, kana in self.ruby if start <= left < right <= end
        ))


class Vocabulary:
    def __init__(self, value: str) -> None:
        hints: list[str] = []
        self.replacements: dict[str, str] = {}
        for line in filter(None, map(str.strip, value.splitlines())):
            before, arrow, after = line.partition("→")
            if not arrow:
                hints.append(line)
                continue
            before, after = before.strip(), after.strip()
            if not all(any(char.isalnum() for char in term) for term in (before, after)) or "→" in after:
                raise ValueError("请将术语校正写为「误写→正确写法」，每行一条。")
            if self.replacements.get(before, after) != after:
                raise ValueError("同一个误写只能有一条校正规则。")
            self.replacements[before] = after
        self.prompt = "、".join(dict.fromkeys(hints)) or None
        aliases = sorted(self.replacements, key=len, reverse=True)
        self.pattern = re.compile("|".join(map(re.escape, aliases))) if aliases else None

    def correct(self, cues: list[Cue]) -> list[Cue]:
        if self.pattern is None:
            return cues
        corrected = []
        for cue in cues:
            text = self.pattern.sub(lambda match: self.replacements[match[0]], cue.text)
            corrected.append(cue if text == cue.text else replace(cue, text=text, ruby=()))
        return corrected


class TranscriptionProvider(ABC):
    @abstractmethod
    def load(self) -> None: ...

    @abstractmethod
    def unload(self) -> None: ...

    @abstractmethod
    def transcribe(self, pcm: bytes, *, align_words: bool, prompt: str | None = None) -> list[dict]: ...


class MlxWhisperProvider(TranscriptionProvider):
    def __init__(self, model_path: Path) -> None:
        self.path = model_path
        self.engine: Any = None
        self.mx: Any = None

    def load(self) -> None:
        if not supports_mlx():
            raise RuntimeError("MLX 需要运行在 Apple Silicon macOS 上。")
        verify(self.path)
        engine = import_module("mlx_whisper.transcribe")
        mx = import_module("mlx.core")
        # Shared loader used by mlx-whisper 0.4.3. Evaluate before reporting the model as loaded.
        model = engine.ModelHolder.get_model(str(self.path), mx.float16)
        mx.eval(model.parameters())
        self.engine = engine
        self.mx = mx

    def unload(self) -> None:
        if self.engine is not None:
            self.mx.synchronize()
            self.engine.ModelHolder.model = None
            self.engine.ModelHolder.model_path = None
            self.mx.clear_cache()
            self.engine = None
            self.mx = None

    def transcribe(self, pcm: bytes, *, align_words: bool, prompt: str | None = None) -> list[dict]:
        if not any(pcm):
            return []
        if self.engine is None:
            self.load()
        import numpy as np

        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        engine: Any = self.engine
        result = engine.transcribe(
            samples, path_or_hf_repo=str(self.path), language="ja", task="transcribe",
            temperature=0.0, condition_on_previous_text=False, word_timestamps=align_words,
            initial_prompt=prompt, verbose=None,
        )
        return result["segments"]


def place_cues(raw: list[dict], chunk: Chunk, total: int) -> list[Cue]:
    cues: list[Cue] = []
    core_start, core_end = chunk.start / RATE, chunk.end / RATE
    for segment in raw:
        text = str(segment["text"])
        ruby = tuple(segment.get("ruby", ()))
        offset = 0
        if not any(char.isalnum() for char in text):
            continue
        start, end = (float(segment[key]) + chunk.offset for key in ("start", "end"))
        if not (math.isfinite(start) and math.isfinite(end)) or end <= start:
            continue
        words = segment.get("words")
        if words and end > core_start and start < core_end:
            # Trim only across a chunk boundary. Keep the native segment text elsewhere.
            if start < core_start or end > core_end:
                selected = []
                for word in words:
                    word_start = float(word["start"]) + chunk.offset
                    word_end = float(word["end"]) + chunk.offset
                    if word_end >= word_start and core_start <= (word_start + word_end) / 2 < core_end:
                        selected.append((word_start, word_end, word))
                if not selected:
                    continue
                start, end = selected[0][0], selected[-1][1]
                text = "".join(item[2]["word"] for item in selected)
                offset = selected[0][2].get("offset", 0)
        elif (chunk.start > 0 or chunk.end < total) and not (
            core_start <= (start + end) / 2 < core_end
        ):
            # Aligners occasionally return no words; assign the segment to its midpoint.
            continue
        start, end = max(core_start, start), min(core_end, end)
        trimmed = text.lstrip().lstrip("!！").lstrip().rstrip()
        if end > start and any(char.isalnum() for char in trimmed):
            prefix = offset + len(text) - len(text.lstrip().lstrip("!！").lstrip())
            spans = tuple((left - prefix, right - prefix, kana)
                          for left, right, kana in ruby if prefix <= left < right <= prefix + len(trimmed))
            cues.append(Cue(start, end, trimmed, spans))
    return sorted(cues, key=lambda cue: cue.start)


def compact(text: str) -> tuple[str, list[int]]:
    letters = []
    positions = []
    for i, char in enumerate(text):
        for normalized in unicodedata.normalize("NFKC", char):
            if normalized.isalnum():
                folded = normalized.casefold()
                letters.extend(folded)
                positions.extend([i] * len(folded))
    return "".join(letters), positions


def merge_boundary(previous: list[Cue], incoming: list[Cue], boundary: float) -> list[Cue]:
    if not previous or not incoming or abs(incoming[0].start - boundary) > 3:
        return incoming
    nearby = [cue for cue in previous if cue.end >= boundary - 3]
    if not nearby:
        return incoming
    left, _ = compact("".join(cue.text for cue in nearby))
    candidates = list(incoming)
    while candidates and candidates[0].start <= nearby[-1].end + 0.15:
        cue = candidates[0]
        right, positions = compact(cue.text)
        overlap = next(
            (length for length in range(min(40, len(left), len(right)), 2, -1)
             if left.endswith(right[:length])), 0,
        )
        if not overlap:
            break
        if overlap < len(right):
            # Use time overlap as a lower bound when trimming duplicated text.
            start = max(nearby[-1].end, cue.start + (cue.end - cue.start) * overlap / len(right))
            if start < cue.end:
                candidates[0] = replace(cue.slice_text(positions[overlap], len(cue.text)), start=start)
                break
        candidates.pop(0)
    return candidates


def stabilize_cues(cues: list[Cue], previous: list[Cue]) -> list[Cue]:
    # An older checkpoint may end after the new chunk's first cue starts.
    after = max((cue.end for cue in previous), default=0)
    ordered: list[Cue] = []
    for cue in cues:
        start = max(after, cue.start)
        if cue.end <= start:
            continue
        if ordered and start < ordered[-1].end:
            preceding = ordered[-1]
            if start - preceding.start < 0.02:
                # Coincident estimates give no reliable split. Keep both utterances in one cue.
                if preceding.text != cue.text:
                    offset = len(preceding.text) + 1
                    spans = preceding.ruby + tuple((a + offset, b + offset, kana) for a, b, kana in cue.ruby)
                    preceding = replace(preceding, text=f"{preceding.text}\n{cue.text}", ruby=spans)
                ordered[-1] = replace(preceding, end=max(preceding.end, cue.end))
                continue
            ordered[-1] = replace(preceding, end=start)
        ordered.append(replace(cue, start=start))
    return ordered
