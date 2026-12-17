"""Private file storage helpers under Flask instance_path with optional Fernet encryption."""

import hashlib
import os
import uuid
from pathlib import Path

from cryptography.fernet import Fernet
from flask import current_app


def _uploads_base(subdir: str) -> Path:
    base = Path(current_app.instance_path) / "uploads" / subdir
    base.mkdir(parents=True, exist_ok=True)
    return base


def _get_fernet() -> Fernet | None:
    key = current_app.config.get("FILE_ENCRYPTION_KEY") or os.environ.get("FILE_ENCRYPTION_KEY")
    if not key:
        return None
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    return Fernet(key_bytes)


def save_private_bytes(
    data: bytes,
    subdir: str,
    extension: str = "png",
    encrypt: bool = False,
) -> tuple[str, str]:
    """
    Store bytes under instance/uploads/<subdir>/<random_uuid>.<ext>.

    Returns (relative_path_from_instance, sha256_hex_of_plaintext).
    """
    clean_ext = extension.lstrip(".").lower()
    filename = f"{uuid.uuid4().hex}.{clean_ext}"
    target_dir = _uploads_base(subdir)
    target_path = target_dir / filename

    digest = hashlib.sha256(data).hexdigest()
    payload = data
    if encrypt:
        fernet = _get_fernet()
        if fernet is not None:
            payload = fernet.encrypt(data)

    target_path.write_bytes(payload)
    rel_path = (Path("uploads") / subdir / filename).as_posix()
    return rel_path, digest


def read_private_bytes(rel_path: str, encrypted: bool = False) -> bytes:
    """Read and optionally decrypt private bytes from instance_path."""
    raw = resolve_private_path(rel_path).read_bytes()
    if encrypted:
        fernet = _get_fernet()
        if fernet is None:
            raise RuntimeError("FILE_ENCRYPTION_KEY is missing to decrypt stored file.")
        return fernet.decrypt(raw)
    return raw


def resolve_private_path(rel_path: str) -> Path:
    """Resolve a stored relative path safely inside instance_path."""
    instance_root = Path(current_app.instance_path).resolve()
    resolved = (instance_root / rel_path).resolve()
    if instance_root not in resolved.parents:
        raise ValueError("Invalid private storage path.")
    return resolved


def delete_private_file(rel_path: str | None) -> None:
    """Safely remove a file inside instance_path if it exists."""
    if not rel_path:
        return
    try:
        path = resolve_private_path(rel_path)
        if path.exists():
            path.unlink()
    except ValueError:
        pass
