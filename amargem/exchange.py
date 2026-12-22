"""Exportação, importação, backup e restauração."""

import json
import os
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__, images, paths
from .config import Config
from .content import display_title, markdown_text, plain_text
from .i18n import _
from .linked import TEXT_SUFFIXES, read_text, write_text
from .migrations import SCHEMA_VERSION
from .models import FIELD_NAMES, Note, new_id
from .notebook import Notebook
from .storage import Storage

EXPORT_FORMATS = ("txt", "md", "json")
FORMAT_VERSION = 1
MAX_UNCOMPRESSED = 2 * 1024**3
DATABASE_ENTRY, CONFIG_ENTRY, MANIFEST_ENTRY = "notas.sqlite3", "config.json", "manifesto.json"
IMAGE_ENTRY = re.compile(r"imagens/([0-9a-f]{32}\.[a-z0-9]{1,5})")


class ExchangeError(ValueError):
    pass


def safe_name(title: str) -> str:
    name = re.sub(r'[\x00-\x1f/\\:*?"<>|]+', " ", title)
    return " ".join(name.split()).strip(". ")[:80] or _("Nota")


def _unused_path(directory: Path, stem: str, suffix: str) -> Path:
    path, number = directory / f"{stem}{suffix}", 2
    while path.exists():
        path = directory / f"{stem} ({number}){suffix}"
        number += 1
    return path


# Exportação


def render(notes: list[Note], format_name: str) -> str:
    if format_name == "json":
        payload = {
            "app": "a-margem", "format": FORMAT_VERSION, "version": __version__,
            "notes": [note.to_dict() for note in notes],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if format_name == "md":
        return "\n---\n\n".join(markdown_text(note) for note in notes)
    blocks = []
    for note in notes:
        title = note.title.strip()
        blocks.append((f"{title}\n{'=' * len(title)}\n\n" if title else "") + plain_text(note) + "\n")
    return "\n\n".join(blocks)


def export_file(notes: list[Note], path: Path) -> None:
    format_name = path.suffix.lower().lstrip(".")
    if format_name not in EXPORT_FORMATS:
        raise ExchangeError(_("Use a extensão .txt, .md ou .json."))
    write_text(path, render(notes, format_name))


def export_folder(notes: list[Note], directory: Path, format_name: str) -> list[Path]:
    """Um arquivo por nota, sem substituir nada que já exista."""
    created = []
    for note in notes:
        path = _unused_path(directory, safe_name(display_title(note)), f".{format_name}")
        write_text(path, render([note], format_name))
        created.append(path)
    return created


def as_document(note: Note, directory: Path, format_name: str = "md") -> Path:
    path = _unused_path(directory, safe_name(display_title(note)), f".{format_name}")
    write_text(path, render([note], format_name))
    return path


# Importação


def import_file(notebook: Notebook, path: Path) -> list[Note]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return _import_json(notebook, path)
    if suffix not in TEXT_SUFFIXES:
        raise ExchangeError(_("Escolha um arquivo .txt, .md ou .json."))
    kind = "text" if suffix == ".txt" else "markdown"
    return [notebook.create(kind, title=path.stem, body=read_text(path))]


def _import_json(notebook: Notebook, path: Path) -> list[Note]:
    try:
        payload = json.loads(path.read_text("utf-8-sig"))
        entries = payload["notes"] if isinstance(payload, dict) else payload
        if not isinstance(entries, list) or not entries:
            raise ValueError
        prepared = [_importable(entry) for entry in entries]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ExchangeError(_("Este JSON não contém notas do À Margem.")) from error
    # Tudo ou nada: um arquivo com erro não deixa uma importação pela metade.
    with notebook.storage.transaction():
        return [notebook.create(**values) for values in prepared]


def _importable(entry: dict[str, Any]) -> dict[str, Any]:
    from .models import clean_changes

    values = {name: entry[name] for name in entry if name in FIELD_NAMES}
    # Vínculos apontam para arquivos do computador de origem e não são importados.
    for name in ("id", "linked_path", "deleted_at", "is_deleted"):
        values.pop(name, None)
    values = clean_changes(values)
    values.setdefault("kind", "text")
    return values


# Backup


def default_backup_name() -> str:
    return f"a-margem-{datetime.now():%Y-%m-%d-%H%M}.zip"


def create_backup(notebook: Notebook, destination: Path) -> None:
    notebook.flush()
    descriptor, temporary_name = tempfile.mkstemp(dir=destination.parent, prefix=".a-margem-")
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with tempfile.TemporaryDirectory() as directory, zipfile.ZipFile(
            temporary, "w", zipfile.ZIP_DEFLATED
        ) as archive:
            copy = Path(directory) / DATABASE_ENTRY
            notebook.storage.copy_to(copy)
            archive.write(copy, DATABASE_ENTRY)
            archive.writestr(CONFIG_ENTRY, json.dumps(notebook.config.values, ensure_ascii=False))
            for name in sorted(notebook.used_images()):
                if path := images.path_of(name):
                    archive.write(path, f"imagens/{name}", zipfile.ZIP_STORED)
            manifest = {
                "app": "a-margem", "format": FORMAT_VERSION, "version": __version__,
                "schema": SCHEMA_VERSION, "created_at": datetime.now().isoformat("T", "seconds"),
                "notes": len(notebook.storage.all()),
            }
            archive.writestr(MANIFEST_ENTRY, json.dumps(manifest, ensure_ascii=False))
        temporary.replace(destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def read_manifest(source: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(source) as archive:
            manifest = json.loads(archive.read(MANIFEST_ENTRY))
            archive.getinfo(DATABASE_ENTRY)
            if sum(item.file_size for item in archive.infolist()) > MAX_UNCOMPRESSED:
                raise ExchangeError(_("O backup é grande demais."))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
        if isinstance(error, ExchangeError):
            raise
        raise ExchangeError(_("Este arquivo não é um backup do À Margem.")) from error
    if manifest.get("app") != "a-margem":
        raise ExchangeError(_("Este arquivo não é um backup do À Margem."))
    if manifest.get("schema", 0) > SCHEMA_VERSION:
        raise ExchangeError(_("Este backup foi criado por uma versão mais recente do À Margem."))
    return manifest


def restore_backup(notebook: Notebook, source: Path, *, settings: bool = True) -> Path:
    """Substitui as notas atuais e devolve o backup de segurança feito antes disso."""
    read_manifest(source)
    config: Config = notebook.config
    with tempfile.TemporaryDirectory(dir=paths.data_dir(), prefix=".restauracao-") as directory:
        staging = Path(directory)
        with zipfile.ZipFile(source) as archive:
            staged_images = []
            for item in archive.infolist():
                if item.filename == DATABASE_ENTRY:
                    (staging / DATABASE_ENTRY).write_bytes(archive.read(item))
                elif match := IMAGE_ENTRY.fullmatch(item.filename):
                    (staging / match[1]).write_bytes(archive.read(item))
                    staged_images.append(match[1])
            stored_settings = _read_settings(archive)
        # Abrir valida a integridade e migra bancos antigos antes de tocar nos dados atuais.
        incoming = Storage(staging / DATABASE_ENTRY)
        try:
            if incoming.recovered_from:
                raise ExchangeError(_("As notas deste backup estão danificadas."))
            incoming.all()
            safety = paths.data_dir() / f"antes-da-restauracao-{new_id()[:6]}-{default_backup_name()}"
            create_backup(notebook, safety)
            for name in staged_images:
                (staging / name).replace(paths.images_dir() / name)
            try:
                incoming.connection.backup(notebook.storage.connection)
            except sqlite3.Error as error:
                raise ExchangeError(_("Não foi possível gravar as notas restauradas.")) from error
        finally:
            incoming.close()
    if settings and stored_settings:
        config.replace(stored_settings)
    notebook.reload()
    return safety


def _read_settings(archive: zipfile.ZipFile) -> dict[str, Any]:
    try:
        settings = json.loads(archive.read(CONFIG_ENTRY))
    except (KeyError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}
