import fcntl
import hashlib
import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import MODEL, RUBY_MODEL, supports_mlx

REPO = "kaiinui/kotoba-whisper-v2.0-mlx"
REVISION = "1a5ac6e52394898ef8996212e849d964e0dfb9ae"
FILES = {
    "config.json": (268, "9f26c8800f97a3fec6a86124d25db3e0a4c79a57"),
    "weights.npz": (1_509_130_112, "81906ca28182e8f7833222fb8331a7c39c68351ae685bd85373734b0ce249762"),
}


@dataclass(frozen=True)
class ModelAsset:
    repo: str
    revision: str
    files: dict[str, tuple[int, str]]


KOTOBA_ASSET = ModelAsset(REPO, REVISION, FILES)
RUBY_ASSET = ModelAsset(
    "hshispeech/Ruby-ASR-1.7B",
    "22839f9416eeb4bf993e3f315d84cac33ab27a6f",
    {
        "verbatim/added_tokens.json": (1_566, "de40784677cbd1843cabe5fbee078c7e042cd0b62155f0810af5a13842e5722a"),
        "verbatim/chat_template.json": (1_161, "75a8cfca24f00de72d796fbfed6858fc9614ef3dabd8696684cc3bc03a9c58ff"),
        "verbatim/config.json": (6_194, "2e74a751548b8ad7d7526d29365ad8144c345d8b412b1152d25dc6698452712f"),
        "verbatim/generation_config.json": (142, "1da527824d81e07118facff437e03f2e24a23311e3bdeb2368973fe77e5f275c"),
        "verbatim/merges.txt": (1_671_853, "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5"),
        "verbatim/model-00001-of-00003.safetensors": (1_987_217_136, "245d78cbd199e0f724701a8232b297c9e8eed2d5a2d2bfd777c98c4fc0c37867"),
        "verbatim/model-00002-of-00003.safetensors": (1_988_300_968, "340dc81cc1182bab20b2284cdef91868c430a62f563c54006547badabee97bd9"),
        "verbatim/model-00003-of-00003.safetensors": (100_673_328, "a0876fb9d8fcd6e39becd2e67adbfaf9f2fba68812a0f4b08debb3f5b548ce71"),
        "verbatim/model.safetensors.index.json": (64_765, "c0a7e781a84a3b067ec2a21856bda09010d364beb7f14add2c0d45da90241528"),
        "verbatim/preprocessor_config.json": (330, "45e120a4eda2c20c5d7f2ea9354e63536bf35e27aa573fb7cdf78017b378770d"),
        "verbatim/special_tokens_map.json": (1_008, "7b376c510ccf9d88bb9bbee41dfc5052122e16e0dec1124a8d8983c59259a9f3"),
        "verbatim/tokenizer.json": (11_429_499, "0499602714160467f2d68b910651d6216020689f1e016be87a2d0019ee3baeab"),
        "verbatim/tokenizer_config.json": (12_487, "4942d005604266809309cabc9f4e9cb89ce855d59b14681fdc0e1cc62ea26c4c"),
        "verbatim/vocab.json": (2_776_833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910"),
    },
)

ALIGNER_ASSET = ModelAsset(
    "mlx-community/Qwen3-ForcedAligner-0.6B-8bit",
    "0e1a68e91d815300c7c9754b2a7639378b23db15",
    {
        "chat_template.json": (1_161, "75a8cfca24f00de72d796fbfed6858fc9614ef3dabd8696684cc3bc03a9c58ff"),
        "config.json": (6_940, "8dc126e1a4ac001acb02f3a9ca6277c8a20a25485fde293bc99eeab3aedc604d"),
        "generation_config.json": (115, "948d089b23bca1d214e768d59c4438365665f52ec6d33678f4062206b3fbbb8c"),
        "merges.txt": (1_671_853, "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5"),
        "model.safetensors": (1_271_924_386, "be19ef8ac4326d032e7673342930b14c2df30bd68c1632493b0f563e30829f91"),
        "model.safetensors.index.json": (79_108, "766eb50873855eeb4d95ab92def358cfd173bfc8c7aabd8635ababa1edf6db79"),
        "preprocessor_config.json": (330, "45e120a4eda2c20c5d7f2ea9354e63536bf35e27aa573fb7cdf78017b378770d"),
        "tokenizer_config.json": (12_666, "3ab80063f8511deb9566e6ad438d17b7a6277fcffd52d92854112f19d36bd81c"),
        "vocab.json": (2_776_833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910"),
    },
)
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def write_json(path: Path, value: object) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete_on_close=False) as file:
        json.dump(value, file, ensure_ascii=False)
        file.close()
        Path(file.name).replace(path)


def fingerprints(path: Path, asset: ModelAsset) -> dict[str, list[int]]:
    found = {}
    for name, (size, _) in asset.files.items():
        file = path / name
        if file.is_file() and not file.is_symlink():
            stat = file.stat()
            if stat.st_size == size:
                found[name] = [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino]
    return found


def is_verified(path: Path, asset: ModelAsset = KOTOBA_ASSET) -> bool:
    found = fingerprints(path, asset)
    return len(found) == len(asset.files) and read_json(path / ".verified.json") == found


def invalid_files(path: Path, asset: ModelAsset = KOTOBA_ASSET) -> list[str]:
    found = fingerprints(path, asset)
    bad = []
    for name, (size, checksum) in asset.files.items():
        if name not in found:
            bad.append(name)
            continue
        with (path / name).open("rb") as file:
            if len(checksum) == 40:
                digest = hashlib.sha1(f"blob {size}\0".encode() + file.read()).hexdigest()
            else:
                digest = hashlib.file_digest(file, "sha256").hexdigest()
        if digest != checksum:
            bad.append(name)
    if fingerprints(path, asset) != found:
        raise RuntimeError("校验期间模型文件发生变化，请重试。")
    if not bad:
        write_json(path / ".verified.json", found)
    else:
        (path / ".verified.json").unlink(missing_ok=True)
    return bad


def verify(path: Path, asset: ModelAsset = KOTOBA_ASSET, *, full: bool = False) -> None:
    if full or not is_verified(path, asset):
        bad = invalid_files(path, asset)
        if bad:
            raise RuntimeError("模型文件缺失或校验失败：" + "、".join(bad) + "。请下载模型。")


def downloaded_bytes(path: Path, asset: ModelAsset = KOTOBA_ASSET) -> int:
    cache = path / ".cache/huggingface/download"
    total = 0
    for name, (size, checksum) in asset.files.items():
        partials = set(cache.glob(f"{name}.*.incomplete")) | set(cache.glob(f"*.{checksum}.*.incomplete"))
        lengths = [0]
        for candidate in (path / name, *partials):
            try:
                stat = candidate.stat()
            except FileNotFoundError:
                continue
            lengths.append(min(stat.st_size, stat.st_blocks * 512) if candidate in partials else stat.st_size)
        total += min(size, max(lengths))
    return total


def download_status(path: Path) -> dict:
    status = read_json(path / ".download.json") or {}
    if status.get("state") == "downloading":
        try:
            with (path / ".download.lock").open("rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return status
        except FileNotFoundError:
            pass
        return {"state": "failed", "error": "下载已中断，可继续下载。"}
    return status


def download(path: Path, asset: ModelAsset = KOTOBA_ASSET) -> None:
    from huggingface_hub import snapshot_download

    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    state = path / ".download.json"
    with (path / ".download.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("已有模型下载正在运行。") from None
        if is_verified(path, asset):
            return
        write_json(state, {"state": "downloading"})
        for attempt in range(3):
            try:
                bad = invalid_files(path, asset)
                if bad:
                    snapshot_download(
                        repo_id=asset.repo, revision=asset.revision, local_dir=path, allow_patterns=bad,
                        max_workers=2, token=False,
                    )
                    bad = invalid_files(path, asset)
                    if bad:
                        snapshot_download(
                            repo_id=asset.repo, revision=asset.revision, local_dir=path, allow_patterns=bad,
                            force_download=True, max_workers=2, token=False,
                        )
                        verify(path, asset, full=True)
                write_json(state, {"state": "ready"})
                return
            except Exception as exc:  # noqa: BLE001 - retry network and filesystem errors at the boundary
                if attempt == 2:
                    # Exception URLs can contain signed download credentials.
                    reason = f"下载或校验失败（{type(exc).__name__}）。请检查网络和可用磁盘空间后重试。"
                    write_json(state, {"state": "failed", "error": reason})
                    raise RuntimeError(reason) from None
                time.sleep(2**attempt)


def model_info(path: Path, asset: ModelAsset = KOTOBA_ASSET, name: str = MODEL) -> dict:
    status = download_status(path)
    return {
        "name": name, "source": f"https://huggingface.co/{asset.repo}", "path": str(path),
        "expectedBytes": sum(size for size, _ in asset.files.values()),
        "downloadedBytes": downloaded_bytes(path, asset), "verified": is_verified(path, asset),
        "downloadState": status.get("state", "missing"), "downloadError": status.get("error"),
        "device": "Apple GPU · MLX" if supports_mlx() else "当前平台不支持 MLX",
    }


def ruby_assets(models: Path) -> tuple[tuple[Path, ModelAsset], ...]:
    return (
        (models / RUBY_MODEL, RUBY_ASSET),
        (models / "qwen3-forced-aligner-0.6b-8bit", ALIGNER_ASSET),
    )


def ruby_ready(models: Path) -> bool:
    return supports_mlx() and all(is_verified(path, asset) for path, asset in ruby_assets(models))


def ruby_info(models: Path) -> dict:
    ruby, aligner = [model_info(path, asset, RUBY_MODEL) for path, asset in ruby_assets(models)]
    for field in ("downloadedBytes", "expectedBytes"):
        ruby[field] += aligner[field]
    states = (ruby["downloadState"], aligner["downloadState"])
    ruby["verified"] = supports_mlx() and ruby["verified"] and aligner["verified"]
    ruby["downloadState"] = next(
        (state for state in ("downloading", "failed", "missing") if state in states), "ready",
    )
    ruby["downloadError"] = ruby["downloadError"] or aligner["downloadError"]
    return ruby
