from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_manifest_files(directory: str | Path, manifest: dict) -> None:
    """Verify bytes, not just declared dataset identities, before consumption."""
    root = Path(directory).resolve()
    if not (root / "_SUCCESS").is_file() or (root / "FAILED").exists():
        raise ValueError("invalid publication markers")
    records = manifest.get("files", [])
    if not records:
        raise ValueError("manifest has no file checksums")
    for record in records:
        path = (root / record["path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("manifest file missing or outside dataset")
        if sha256_file(path) != record["sha256"]:
            raise ValueError(f"manifest checksum mismatch: {record['path']}")


def source_tree_hash(root: str | Path) -> str:
    root = Path(root)
    paths = sorted((root / "src" / "quant_lab").rglob("*.py"))
    return sha256_bytes(canonical_json({p.relative_to(root).as_posix(): sha256_file(p) for p in paths}))


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")


def write_json(path: str | Path, value: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(value, file, ensure_ascii=False, indent=2, sort_keys=True)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


@contextmanager
def atomic_directory(target: str | Path, tmp_root: str | Path) -> Iterator[Path]:
    """Build a complete directory under tmp_root and publish it with one rename."""

    target = Path(target)
    tmp_root = Path(tmp_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f"{target.name}.building-", dir=tmp_root))
    try:
        yield temporary
        (temporary / "_SUCCESS").write_text("complete\n", encoding="ascii")
        if target.exists():
            if not (target / "_SUCCESS").exists():
                raise FileExistsError(f"existing target is incomplete: {target}")
            shutil.rmtree(temporary)
        else:
            os.replace(temporary, target)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def git_state(repo_root: str | Path) -> dict[str, Any]:
    root = Path(repo_root)
    try:
        inside = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=root,
            text=True,
            capture_output=True,
            check=True,
        ).stdout.strip()
        if inside != "true":
            return {"git_commit": None, "git_dirty": None}
    except (OSError, subprocess.CalledProcessError):
        return {"git_commit": None, "git_dirty": None}
    commit_result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, text=True, capture_output=True)
    commit = commit_result.stdout.strip() if commit_result.returncode == 0 else None
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, text=True, capture_output=True, check=True
        ).stdout.strip()
    )
    return {"git_commit": commit, "git_dirty": dirty}
