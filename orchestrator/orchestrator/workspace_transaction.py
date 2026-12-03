"""Verified workspace snapshots used to roll back implementation attempts."""

import hashlib
import shutil
from pathlib import Path


def _manifest(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*") if path.is_file()
    }


def create_snapshot(work_dir: Path, backup_dir: Path) -> dict[str, str]:
    """Copy a workspace to an external backup and return its file manifest."""
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    backup_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(work_dir, backup_dir)
    return _manifest(backup_dir)


def restore_snapshot(backup_dir: Path, work_dir: Path,
                     expected_manifest: dict[str, str]) -> None:
    """Restore a workspace and raise if the restored bytes do not match."""
    if not backup_dir.is_dir():
        raise FileNotFoundError(f"workspace snapshot is missing: {backup_dir}")
    if work_dir.exists():
        shutil.rmtree(work_dir)
    shutil.copytree(backup_dir, work_dir)
    actual = _manifest(work_dir)
    if actual != expected_manifest:
        raise RuntimeError("workspace rollback verification failed")
