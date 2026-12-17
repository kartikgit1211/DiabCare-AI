"""Private file storage helpers under Flask instance_path (outside static/)."""

import hashlib
import uuid
from pathlib import Path

from flask import current_app


def _uploads_base(subdir: str) -> Path:
    base = Path(current_app.instance_path) / "uploads" / subdir
    base.mkdir(parents=True, exist_ok=True)
    return base


def save_private_bytes(data: bytes, subdir: str, extension: str = "png") -> tuple[str, str]:
    """
    Store bytes under instance/uploads/<subdir>/<random_uuid>.<ext>.

    Returns (relative_path_from_instance, sha256_hex).
    """
    clean_ext = extension.lstrip(".").lower()
    filename = f"{uuid.uuid4().hex}.{clean_ext}"
    target_dir = _uploads_base(subdir)
    target_path = target_dir / filename
    target_path.write_bytes(data)

    rel_path = (Path("uploads") / subdir / filename).as_posix()
    digest = hashlib.sha256(data).hexdigest()
    return rel_path, digest


def resolve_private_path(rel_path: str) -> Path:
    """Resolve a stored relative path safely inside instance_path."""
    instance_root = Path(current_app.instance_path).resolve()
    resolved = (instance_root / rel_path).resolve()
    if instance_root not in resolved.parents:
        raise ValueError("Invalid private storage path.")
    return resolved
