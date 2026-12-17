import json
import subprocess
import threading
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.config import MODEL, RUBY_MODEL, Settings
from app.main import create_app
from app.repositories.jobs import Missing, Repository
from app.services.audio import CORE_FRAMES, RATE, next_chunk, normalize, probe, read_chunk, wav_frames
from app.services.model_manager import model_info
from app.services.ruby_asr import aligned_cues, split_readings
from app.services.transcription import (
    Cue,
    TranscriptionProvider,
    merge_boundary,
    place_cues,
    stabilize_cues,
)
from app.workers.transcribe import Worker


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data=tmp_path / "data", web_port=3000, api_port=8000))
    with TestClient(app, base_url="http://127.0.0.1:8000") as test:
        yield test, app.state.repo


def wav(path: Path, seconds: int) -> Path:
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        for _ in range(seconds):
            file.writeframesraw(bytes(RATE * 2))
    return path


def upload(client: TestClient, path: Path, name: str = "東京 会议録.wav") -> dict:
    with path.open("rb") as file:
        result = client.post("/api/transcriptions", data={"model": MODEL},
                             files={"file": (name, file, "application/octet-stream")})
    assert result.status_code == 201, result.text
    return result.json()


class FixtureProvider(TranscriptionProvider):
    """Emit deterministic boundaries to test state transitions without a GPU."""

    def __init__(self, interruption=None):
        self.calls = 0
        self.loads = 0
        self.interruption = interruption

    def load(self) -> None:
        self.loads += 1

    def unload(self) -> None:
        pass

    def transcribe(self, pcm: bytes, *, align_words: bool, prompt: str | None = None) -> list[dict]:
        self.calls += 1
        if self.interruption:
            self.interruption(self.calls)
        start = 2.3 if align_words and self.calls > 1 else 0.25
        return [{"start": start, "end": start + 0.4, "text": f"テスト{self.calls}"}]


def run_next(repo: Repository, provider: FixtureProvider, key: str) -> None:
    job = repo.claim()
    assert job is not None and job.id == key
    Worker(repo, provider).process(key)


def test_api_audio_export_edit_search_and_delete(client, tmp_path):
    api, repo = client
    assert api.get("/api/health").json() == {"status": "ok", "workerOnline": False}
    assert api.get("/api/models").json()["verified"] is False
    assert api.post("/api/models/load").status_code == 503
    assert api.get("/api/system/info").json()["ffmpegAvailable"]
    imported = upload(api, wav(tmp_path / "input.wav", 1))
    key = imported["id"]
    path = f"/api/transcriptions/{key}"
    assert imported["duration"] == 1
    assert imported["mediaFormat"] == "WAV"
    assert imported["status"] == "pending"
    assert api.get("/api/transcriptions", params={"q": "東京 会"}).json()[0]["id"] == key
    assert api.get("/api/transcriptions", params={"q": "%"}).json() == []
    assert api.delete(path).status_code == 409
    assert api.get(f"{path}/audio").status_code == 404

    run_next(repo, FixtureProvider(), key)
    info = api.get(path).json()
    assert info["status"] == "completed"
    assert info["progress"] == 1
    assert info["segments"] == [{"id": 1, "start": 0.25, "end": 0.65, "text": "テスト1"}]
    event = api.get(f"{path}/events")
    assert event.headers["content-type"].startswith("text/event-stream")
    assert json.loads(event.text.split("data: ")[1])["status"] == "completed"
    assert api.head(f"{path}/audio").headers["accept-ranges"] == "bytes"
    audio = api.get(f"{path}/audio", headers={"Range": "bytes=0-15"})
    assert audio.status_code == 206 and len(audio.content) == 16
    assert audio.content.startswith(b"RIFF")

    assert api.patch(f"{path}/segments/1", json={"text": "更新しました。"}).json()["text"] == "更新しました。"
    assert api.get(f"{path}/export?format=txt").text == "更新しました。\n"
    assert "[00:00:00 - 00:00:00]" in api.get(f"{path}/export?format=timestamped").text
    assert api.get(f"{path}/export?format=json").json()["text"] == "更新しました。"
    srt = api.get(f"{path}/export?format=srt")
    assert srt.text == "1\n00:00:00,250 --> 00:00:00,650\n更新しました。\n\n"
    assert "filename*=UTF-8''" in srt.headers["content-disposition"]
    assert api.get(f"{path}/export?format=vtt").text == "WEBVTT\n\n1\n00:00:00.250 --> 00:00:00.650\n更新しました。\n\n"
    assert api.get(f"{path}/export?format=md").text.startswith("# 東京 会议録.wav")

    assert api.post(f"{path}/retry").json()["status"] == "pending"
    assert api.get(path).json()["segments"] == []
    assert api.post(f"{path}/cancel").json()["status"] == "cancelled"
    source = repo.source(repo.get(key))
    assert api.delete(path).status_code == 204
    assert not source.exists() and not repo.audio(key).exists()
    with pytest.raises(Missing):
        repo.get(key)


def test_abort_active_and_resume_committed_chunk(client, tmp_path):
    api, repo = client
    key = upload(api, wav(tmp_path / "active.wav", 30))["id"]
    path = f"/api/transcriptions/{key}"
    blocked, released = threading.Event(), threading.Event()

    def pause_second(call: int):
        if call == 2:
            blocked.set()
            assert released.wait(8)

    provider = FixtureProvider(pause_second)
    worker = threading.Thread(target=run_next, args=(repo, provider, key))
    worker.start()
    try:
        assert blocked.wait(8)
        job = api.get(path).json()
        assert job["status"] == "running"
        assert job["processedDuration"] == 24
        assert job["progress"] == pytest.approx(0.8)
        assert api.post(f"{path}/cancel").json()["cancelRequested"]
    finally:
        released.set()
        worker.join(10)
    job = api.get(path).json()
    assert job["status"] == "cancelled"
    assert len(job["segments"]) == 1
    assert not repo.partial(key).exists()
    assert api.post(f"{path}/retry").json()["processedDuration"] == 24
    run_next(repo, provider, key)
    resumed = api.get(path).json()
    assert resumed["status"] == "completed"
    assert [item["text"] for item in resumed["segments"]] == ["テスト1", "テスト3"]
    assert resumed["segments"][1]["start"] == pytest.approx(24.3)


def test_japanese_readings_follow_saved_transcript(client, tmp_path):
    api, repo = client
    key = upload(api, wav(tmp_path / "readings.wav", 1))["id"]
    path = f"/api/transcriptions/{key}"
    assert api.get(f"{path}/readings").json() == []
    run_next(repo, FixtureProvider(), key)

    original = "東京で会議です。\n🙂 𰻞 Claude Code"
    assert api.patch(f"{path}/segments/1", json={"text": original}).status_code == 200
    result = api.get(f"{path}/readings")
    assert result.status_code == 200
    [reading] = result.json()
    assert reading["id"] == 1
    tokens = reading["tokens"]
    assert "".join(token["text"] for token in tokens) == original
    assert tokens[:3] == [
        {"text": "東京", "kana": "とうきょう"},
        {"text": "で", "kana": None},
        {"text": "会議", "kana": "かいぎ"},
    ]
    assert {"text": "𰻞", "kana": None} in tokens
    assert api.get(f"{path}/export?format=txt").text == original + "\n"

    updated = "京都へ行く。"
    assert api.patch(f"{path}/segments/1", json={"text": updated}).status_code == 200
    tokens = api.get(f"{path}/readings").json()[0]["tokens"]
    assert "".join(token["text"] for token in tokens) == updated
    assert tokens[0] == {"text": "京都", "kana": "きょうと"}


def test_bookmarks_follow_audio_across_retranscription(client, tmp_path):
    api, repo = client
    key = upload(api, wav(tmp_path / "bookmarked.wav", 1))["id"]
    path = f"/api/transcriptions/{key}"
    run_next(repo, FixtureProvider(), key)
    create = f"{path}/segments/1/bookmark"
    payload = {"start": 0.25, "end": 0.65, "note": "  助词を確認  "}
    assert api.post(create, json={**payload, "end": 0.75}).status_code == 409
    bookmark = api.post(create, json=payload).json()
    assert bookmark["note"] == "助词を確認"
    saved = f"/api/bookmarks/{bookmark['id']}"
    assert api.patch(saved, json={"note": "再听一遍"}).json()["note"] == "再听一遍"
    assert api.post(create, json=payload).json()["note"] == "再听一遍"

    assert api.patch(f"{path}/segments/1", json={"text": "京都で会議です。"}).status_code == 200
    assert api.post(f"{path}/retry").status_code == 200
    assert api.get(path).json()["segments"] == []
    [item] = api.get("/api/bookmarks").json()
    assert (item["jobId"], item["start"], item["end"]) == (key, 0.25, 0.65)
    assert item["text"] == "京都で会議です。"
    assert item["note"] == "再听一遍"
    assert item["audioAvailable"]
    claimed = repo.claim()
    assert claimed is not None and claimed.id == key
    repo.prepared(key, RATE)
    assert repo.checkpoint(key, 0, RATE, [Cue(0.3, 0.7, "別の区切り。")], 0.1)
    [item] = api.get(path).json()["bookmarks"]
    assert (item["id"], item["start"], item["end"]) == (bookmark["id"], 0.25, 0.65)
    assert api.post(create, json=payload).status_code == 409

    assert api.delete(saved).status_code == 204
    assert api.get(path).json()["bookmarks"] == []
    assert api.post(create, json={**payload, "start": 0.3, "end": 0.7}).status_code == 200
    assert api.delete(path).status_code == 204
    assert api.get("/api/bookmarks").json() == []


def test_worker_failure_and_restart_recover(client, tmp_path):
    api, repo = client
    key = upload(api, wav(tmp_path / "restart.wav", 49))["id"]
    path = f"/api/transcriptions/{key}"

    def fail_second(call: int):
        if call == 2:
            raise ValueError("sensitive transcript content")

    provider = FixtureProvider(fail_second)
    run_next(repo, provider, key)
    row = api.get(path).json()
    assert row["status"] == "failed" and row["processedDuration"] == 24
    assert "sensitive" not in row["error"]
    api.post(f"{path}/retry")
    claimed = repo.claim()
    assert claimed is not None and claimed.status == "preprocessing"
    repo.prepared(key, 49 * RATE)
    repo.recover()
    assert api.get(path).json()["status"] == "interrupted"
    api.post(f"{path}/retry")
    run_next(repo, provider, key)
    result = api.get(path).json()
    assert result["status"] == "completed"
    assert result["processedDuration"] == 49
    assert [item["id"] for item in result["segments"]] == [1, 2, 3]
    assert [item["text"] for item in result["segments"]] == ["テスト1", "テスト3", "テスト4"]


def test_local_origin_and_invalid_media_rejected(client, tmp_path):
    api, repo = client
    assert api.get("/api/health", headers={"Host": "outside.example"}).status_code == 400
    assert api.get("/api/health", headers={"Origin": "https://outside.example"}).status_code == 403
    allowed = api.get("/api/health", headers={"Origin": "http://127.0.0.1:3000"})
    assert allowed.headers["access-control-allow-origin"] == "http://127.0.0.1:3000"
    response = api.post("/api/transcriptions", data={"model": MODEL},
                        files={"file": ("../偽物.wav", b"not audio")})
    assert response.status_code == 422
    assert not list((repo.settings.data / "uploads").iterdir())
    assert not list((repo.settings.data / "temp").glob("*.upload.part"))
    assert api.get("/api/transcriptions/invalid").status_code == 422
    traversal = upload(api, wav(tmp_path / "source.wav", 1), "../../日本語 sample.wav")
    assert traversal["fileName"] == "日本語 sample.wav"
    assert repo.source(repo.get(traversal["id"])).name == traversal["id"] + ".wav"


def test_ffmpeg_extracts_video_audio_and_prepares_compatible_playback(client, tmp_path):
    api, repo = client
    video = tmp_path / "会議 test.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=48x48:r=12",
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", "2",
         "-c:v", "mpeg4", "-c:a", "aac", str(video)], check=True,
    )
    assert probe(video).duration == pytest.approx(2, abs=0.05)
    output = tmp_path / "d.wav"
    assert normalize(video, output, 10, lambda: False) / RATE == pytest.approx(2, abs=0.08)
    with wave.open(str(output), "rb") as result:
        assert (result.getnchannels(), result.getframerate(), result.getsampwidth()) == (1, RATE, 2)

    job = upload(api, video, video.name)
    path = f"/api/transcriptions/{job['id']}"
    assert api.get(f"{path}/video/status").json()["status"] == "idle"
    assert api.post(f"{path}/video/prepare").status_code == 200
    assert api.post(f"{path}/video/prepare").status_code == 200
    deadline = time.monotonic() + 10
    while (state := api.get(f"{path}/video/status").json())["status"] == "preparing":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert state == {"status": "ready", "audioOffset": 0, "error": None}
    assert api.head(f"{path}/video").headers["accept-ranges"] == "bytes"
    media = api.get(f"{path}/video", headers={"Range": "bytes=0-15"})
    assert media.status_code == 206 and media.headers["content-type"] == "video/mp4"
    assert b"ftyp" in media.content
    cached = repo.video(job["id"])
    codec = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                     "stream=codec_name", "-of", "csv=p=0", str(cached)], text=True)
    assert codec.strip() == "h264"
    run_next(repo, FixtureProvider(), job["id"])
    assert api.get(f"{path}/audio").status_code == 200
    assert api.delete(path).status_code == 204
    assert not cached.exists()


def test_real_two_hour_media_chunk_offsets(tmp_path):
    source, output = tmp_path / "long.flac", tmp_path / "normalized.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono",
         "-t", "7201", str(source)], check=True,
    )
    assert probe(source).duration == 7201
    frames = normalize(source, output, 7400, lambda: False)
    assert frames == wav_frames(output) == 7201 * RATE
    final = next_chunk(7200 * RATE, frames)
    assert len(read_chunk(output, final)) == 3 * RATE * 2
    cues = place_cues([{"start": 2.2, "end": 2.9, "text": "終わり"}], final, frames)
    assert cues == [Cue(7200.2, 7200.9, "終わり")]


def test_word_boundary_ownership_and_deduplication():
    total = 2 * CORE_FRAMES
    first = next_chunk(0, total)
    second = next_chunk(first.end, total)
    raw = {"start": 22.7, "end": 25, "text": "新しいプロジェクトです。", "words": [
        {"start": 22.7, "end": 23.7, "word": "新しい"},
        {"start": 23.7, "end": 24.6, "word": "プロジェクト"},
        {"start": 24.6, "end": 25, "word": "です。"},
    ]}
    assert place_cues([raw], first, total) == [Cue(22.7, 23.7, "新しい")]
    assert second.offset == 22
    first_cue = Cue(21.8, 24.1, "新しいプロジェクト")
    second_cue = Cue(23.7, 25.0, "プロジェクトです。")
    combined = merge_boundary([first_cue], [second_cue], 24.0)
    assert combined[0].text == "です。" and combined[0].start >= 24.1


def test_chunk_boundary_moves_to_a_pause(tmp_path):
    audio = tmp_path / "pause.wav"
    speaking = b"\x90\x0f"
    pause_start = int(23.35 * RATE)
    pause_end = int(23.60 * RATE)
    with wave.open(str(audio), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        file.writeframesraw(speaking * pause_start)
        file.writeframesraw(bytes(2 * (pause_end - pause_start)))
        file.writeframesraw(speaking * (50 * RATE - pause_end))

    first = next_chunk(0, 50 * RATE, audio)
    assert pause_start < first.end < pause_end
    assert first.read_end - first.end == 2 * RATE
    resumed = next_chunk(first.end, 50 * RATE, audio)
    assert resumed.start == first.end
    assert resumed.read_end - resumed.read_start <= 30 * RATE


def test_rejects_punctuation_and_keeps_overlapping_speech():
    frames = 8 * RATE
    chunk = next_chunk(0, frames)
    raw = [
        {"start": 0.5, "end": 4.0, "text": "!開始します。"},
        {"start": 0.6, "end": 4.0, "text": "!"},
        {"start": 2.0, "end": 3.0, "text": "質問します。"},
        {"start": 2.0, "end": 3.5, "text": "回答します。"},
        {"start": 3.6, "end": 4.0, "text": "！…"},
    ]
    cues = stabilize_cues(place_cues(raw, chunk, frames), [])
    assert cues == [Cue(0.5, 2.0, "開始します。"), Cue(2.0, 3.5, "質問します。\n回答します。")]

    # A recording interrupted before the upgrade may have a saved cue crossing the checkpoint.
    legacy = [Cue(23.0, 24.4, "前の発言")]
    assert stabilize_cues([Cue(24.0, 25.0, "次の発言")], legacy) == [Cue(24.4, 25.0, "次の発言")]


def test_vocabulary_is_local_and_kept_when_retrying(client, tmp_path):
    api, repo = client
    source = wav(tmp_path / "names.wav", 2)
    vocabulary = "Claude Code\n藤井風邪→藤井風\n藤井→別の名前"
    with source.open("rb") as content:
        response = api.post("/api/transcriptions", data={"vocabulary": vocabulary, "model": MODEL},
                            files={"file": ("names.wav", content)})
    assert response.status_code == 201
    key = response.json()["id"]

    class NamesProvider(FixtureProvider):
        def transcribe(self, pcm: bytes, *, align_words: bool, prompt: str | None = None) -> list[dict]:
            assert prompt == "Claude Code"
            return [{"start": 0.2, "end": 1.5, "text": "藤井風邪さんも風邪だそうです。"}]

    for _ in range(2):
        run_next(repo, NamesProvider(), key)
        assert api.get(f"/api/transcriptions/{key}").json()["segments"][0]["text"] == (
            "藤井風さんも風邪だそうです。"
        )
        assert api.post(f"/api/transcriptions/{key}/retry").status_code == 200
    assert repo.get(key).vocabulary == vocabulary


def test_upgrade_keeps_old_transcript(client, tmp_path):
    api, repo = client
    key = upload(api, wav(tmp_path / "older.wav", 1))["id"]
    run_next(repo, FixtureProvider(), key)
    with repo.engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE transcriptions DROP COLUMN vocabulary")
        conn.exec_driver_sql("ALTER TABLE transcriptions DROP COLUMN model")
        conn.exec_driver_sql("ALTER TABLE segments DROP COLUMN ruby")
    repo.initialize()
    repo.initialize()
    assert repo.get(key).vocabulary == ""
    old = api.get(f"/api/transcriptions/{key}").json()
    assert old["model"] == MODEL and old["segments"][0]["text"] == "テスト1"
    assert api.get(f"/api/transcriptions/{key}/readings").status_code == 200


def test_ruby_default_alignment_and_readings(client, tmp_path, monkeypatch):
    api, repo = client
    source = wav(tmp_path / "ruby.wav", 4)

    def submit():
        with source.open("rb") as audio:
            return api.post("/api/transcriptions", files={"file": ("ruby.wav", audio)})

    assert api.get("/api/models").json()["defaultModel"] == RUBY_MODEL
    assert submit().status_code == 409
    monkeypatch.setattr("app.api.local.ruby_ready", lambda _: True)
    submitted = submit()
    assert submitted.status_code == 201 and submitted.json()["model"] == RUBY_MODEL
    key = submitted.json()["id"]
    path = f"/api/transcriptions/{key}"

    class RubyFixture(FixtureProvider):
        def transcribe(self, pcm: bytes, *, align_words: bool, prompt: str | None = None) -> list[dict]:
            text, ruby = split_readings("風[カゼ]です。次[つぎ]。")
            words = [SimpleNamespace(text=word, start_time=start, end_time=end) for word, start, end in (
                ("風", 0.2, 0.5), ("です", 0.5, 1.2), ("次", 2.0, 2.5),
            )]
            return aligned_cues(text, ruby, words, duration=4)

    default = FixtureProvider()
    worker = Worker(repo, default)
    worker.providers[RUBY_MODEL] = RubyFixture()
    assert repo.claim()
    worker.process(key)
    result = api.get(path).json()
    assert result["model"] == RUBY_MODEL and result["status"] == "completed"
    assert default.loads == 0
    assert [(cue["start"], cue["end"], cue["text"]) for cue in result["segments"]] == [
        (0.2, 1.2, "風です。"), (2.0, 2.5, "次。"),
    ]
    readings = api.get(f"{path}/readings").json()
    assert readings[0]["tokens"][0] == {"text": "風", "kana": "かぜ"}
    assert readings[1]["tokens"][0] == {"text": "次", "kana": "つぎ"}
    assert api.get(f"{path}/export?format=json").json()["model"] == RUBY_MODEL
    assert api.patch(f"{path}/segments/1", json={"text": "今日です。"}).status_code == 200
    assert api.get(f"{path}/readings").json()[0]["tokens"][0] == {"text": "今日", "kana": "きょう"}
    assert api.post(f"{path}/retry").json()["model"] == RUBY_MODEL


def test_unverified_model_progress(tmp_path):
    model = tmp_path / "models"
    partials = model / ".cache/huggingface/download"
    partials.mkdir(parents=True)
    fake = partials / "weights.npz.checksum.incomplete"
    fake.write_bytes(bytes(128))
    assert model_info(model)["downloadedBytes"] == 128
    assert model_info(model)["verified"] is False
