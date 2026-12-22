"""Cópias internas das imagens anexadas às notas."""

import hashlib
from pathlib import Path

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib

from . import paths
from .i18n import _

MAX_BYTES = 40 * 1024 * 1024
EXTENSIONS = {"jpeg": "jpg", "svg": "svg", "png": "png", "webp": "webp", "gif": "gif"}


class ImageError(ValueError):
    pass


def store(content: bytes) -> dict[str, object]:
    """Guarda a imagem e devolve os dados da nota, com as dimensões originais."""
    if len(content) > MAX_BYTES:
        raise ImageError(_("A imagem passa de 40 MB."))
    digest = hashlib.sha256(content).hexdigest()[:32]
    temporary = paths.images_dir() / f".{digest}.parcial"
    temporary.write_bytes(content)
    try:
        info, width, height = GdkPixbuf.Pixbuf.get_file_info(str(temporary))
        if info is None or width < 1 or height < 1:
            raise ImageError(_("Este arquivo não é uma imagem compatível."))
        name = f"{digest}.{EXTENSIONS.get(info.get_name(), info.get_extensions()[0])}"
        temporary.replace(paths.images_dir() / name)
    finally:
        temporary.unlink(missing_ok=True)
    return {"image": name, "width": width, "height": height}


def store_file(source: Path) -> dict[str, object]:
    try:
        if source.stat().st_size > MAX_BYTES:
            raise ImageError(_("A imagem passa de 40 MB."))
        return store(source.read_bytes())
    except (OSError, GLib.Error) as error:
        raise ImageError(_("Não foi possível ler a imagem.")) from error


def path_of(name: str) -> Path | None:
    if not name or "/" in name or name.startswith("."):
        return None
    path = paths.images_dir() / name
    return path if path.is_file() else None


def remove_unused(used: set[str]) -> int:
    removed = 0
    for path in paths.images_dir().iterdir():
        if path.is_file() and path.name not in used:
            path.unlink()
            removed += 1
    return removed
