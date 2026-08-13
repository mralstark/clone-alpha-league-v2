from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.agent.contract import CONTRACT_HASH, PROTOCOL_VERSION  # noqa: E402
from app.config import Settings  # noqa: E402

MAX_ARCHIVE_BYTES = 2 * 1024**3
MAX_EXTRACTED_BYTES = 4 * 1024**3
MAX_MEMBERS = 2_000


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_extract(archive: Path, destination: Path) -> None:
    if archive.stat().st_size > MAX_ARCHIVE_BYTES:
        raise RuntimeError("RETURN_TO_OWNER.zip is unexpectedly large")
    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        if len(members) > MAX_MEMBERS:
            raise RuntimeError("RETURN_TO_OWNER.zip contains too many files")
        if sum(item.file_size for item in members) > MAX_EXTRACTED_BYTES:
            raise RuntimeError("RETURN_TO_OWNER.zip expands beyond the safe limit")
        for item in members:
            relative = PurePosixPath(item.filename)
            if relative.is_absolute() or ".." in relative.parts:
                raise RuntimeError(f"Unsafe ZIP member: {item.filename}")
            unix_mode = (item.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise RuntimeError(f"Symlinks are not accepted: {item.filename}")
        bad = zf.testzip()
        if bad:
            raise RuntimeError(f"Corrupt ZIP member: {bad}")
        zf.extractall(destination)


def validate_return(extracted: Path, settings: Settings) -> dict[str, object]:
    result = extracted / "result"
    manifest_path = result / "return_manifest.json"
    adapter_dir = result / "final_adapter"
    if not manifest_path.is_file():
        raise RuntimeError("result/return_manifest.json is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = {
        "artifact_type": "peft_lora_adapter",
        "protocol_version": PROTOCOL_VERSION,
        "action_schema_version": "action-registry-v2.1",
        "contract_hash": CONTRACT_HASH,
        "base_model": settings.base_model,
        "base_model_revision": settings.base_model_revision,
        "release_status": "PASS",
    }
    mismatches = {
        key: {"received": manifest.get(key), "expected": value}
        for key, value in expected.items()
        if manifest.get(key) != value
    }
    if mismatches:
        raise RuntimeError(f"Returned adapter is incompatible: {mismatches}")
    required = {"adapter_config.json", "adapter_model.safetensors"}
    if not required.issubset({item.name for item in adapter_dir.iterdir()}):
        raise RuntimeError("final_adapter does not contain the required PEFT files")
    declared = manifest.get("adapter_files")
    if not isinstance(declared, dict) or not declared:
        raise RuntimeError("return_manifest has no adapter file hashes")
    for relative, metadata in declared.items():
        safe = PurePosixPath(str(relative))
        if safe.is_absolute() or ".." in safe.parts:
            raise RuntimeError(f"Unsafe adapter path in manifest: {relative}")
        path = adapter_dir.joinpath(*safe.parts)
        if not path.is_file():
            raise RuntimeError(f"Declared adapter file is missing: {relative}")
        if sha256_file(path) != metadata.get("sha256"):
            raise RuntimeError(f"Adapter SHA256 mismatch: {relative}")
        if path.stat().st_size != int(metadata.get("size", -1)):
            raise RuntimeError(f"Adapter size mismatch: {relative}")
    return manifest


def install(archive: Path, project_root: Path) -> Path:
    settings = Settings(_env_file=None)
    artifacts_root = project_root / "artifacts" / "alfa_agent_v2_1"
    target = artifacts_root / "final_adapter"
    runtime_manifest = artifacts_root / "runtime_manifest.json"
    artifacts_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="alfa-agent-import-") as temporary:
        extracted = Path(temporary)
        safe_extract(archive, extracted)
        returned = validate_return(extracted, settings)
        staged = artifacts_root / ".final_adapter.staged"
        if staged.exists():
            shutil.rmtree(staged)
        shutil.copytree(extracted / "result" / "final_adapter", staged)

        if target.exists():
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            backup = artifacts_root / f"final_adapter.backup.{stamp}"
            target.rename(backup)
        staged.rename(target)
        installed_manifest = {
            **returned,
            "installed_at": datetime.now(UTC).isoformat(),
            "source_archive": archive.name,
            "source_archive_sha256": sha256_file(archive),
        }
        runtime_manifest.write_text(
            json.dumps(installed_manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return runtime_manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate and install a PASS Alfa Agent v2.1 PEFT adapter."
    )
    parser.add_argument("archive", type=Path, help="Path to RETURN_TO_OWNER.zip")
    args = parser.parse_args()
    archive = args.archive.expanduser().resolve()
    if not archive.is_file():
        raise FileNotFoundError(archive)
    root = Path(__file__).resolve().parents[1]
    manifest = install(archive, root)
    print(f"Adapter installed. Runtime manifest: {manifest}")
    print("Set AGENT_PROVIDER=local_peft and restart the backend.")


if __name__ == "__main__":
    main()
