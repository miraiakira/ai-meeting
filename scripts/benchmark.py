import json
import resource
import sys
import tempfile
import time
from pathlib import Path

from app.core.config import Settings
from app.services.audio import RATE, next_chunk, normalize, read_chunk
from app.services.transcription import MlxWhisperProvider, place_cues


def main() -> None:
    source = Path(sys.argv[1]).resolve()
    provider = MlxWhisperProvider(Settings().model_path)
    with tempfile.TemporaryDirectory() as directory:
        audio = Path(directory) / "test.wav"
        frames = normalize(source, audio, 24, lambda: False)
        chunk = next_chunk(0, frames)
        before = time.perf_counter()
        provider.load()
        loaded = time.perf_counter()
        cues = place_cues(provider.transcribe(read_chunk(audio, chunk), align_words=False), chunk, frames)
        elapsed = time.perf_counter() - loaded
        result = {
            "modelLoadSeconds": loaded - before,
            "audioSeconds": frames / RATE,
            "inferenceSeconds": elapsed,
            "rtf": elapsed / (frames / RATE),
            "peakRssBytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "text": "\n".join(cue.text for cue in cues),
            "segments": [vars(cue) for cue in cues],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if "プロジェクト" not in result["text"]:
            raise SystemExit("真实识别验收未通过")


if __name__ == "__main__":
    main()
