"""Persistência das notas em SQLite."""

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from . import paths
from .migrations import migrate
from .models import FIELD_NAMES, REVISION_FIELDS, Note, clean_changes, new_id, now

COLUMNS = tuple(name for name in FIELD_NAMES if name != "tags")
BOOLEAN_COLUMNS = tuple(
    name for name in COLUMNS if name.startswith("is_") or name == "reminder_fired"
)
# Posição, visibilidade e afins não contam como edição do conteúdo.
EDIT_FIELDS = {*REVISION_FIELDS, "tags", "reminder_at", "reminder_repeat"}
MAX_REVISIONS = 200
COALESCE_SECONDS = 3.0
SELECT = """
SELECT notes.*, (
    SELECT json_group_array(name) FROM (
        SELECT tags.name FROM tags JOIN note_tags ON tags.id = note_tags.tag_id
        WHERE note_tags.note_id = notes.id ORDER BY tags.name
    )
) AS tag_names FROM notes
"""


class NoteNotFoundError(KeyError):
    pass


class Storage:
    def __init__(self, path: Path | None = None):
        self.path = path or paths.database_path()
        self.recovered_from: Path | None = None
        self.connection = self._open()

    # Abertura e recuperação

    def _open(self) -> sqlite3.Connection:
        existed = self.path.exists()
        try:
            connection = self._connect(check=existed)
        except sqlite3.DatabaseError as error:
            if isinstance(error, sqlite3.OperationalError) and not _is_corruption(error):
                raise
            self._set_aside_corrupted()
            connection = self._connect(check=False)
        self.path.chmod(0o600)
        return connection

    def _connect(self, check: bool) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = FULL")
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA cache_size = -1024")
            if check and connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("banco corrompido")
            migrate(connection, self.path)
        except BaseException:
            connection.close()
            raise
        return connection

    def _set_aside_corrupted(self) -> None:
        """Preserva o arquivo danificado e volta à última cópia automática íntegra."""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        for suffix in ("", "-wal", "-shm"):
            source = Path(f"{self.path}{suffix}")
            if source.exists():
                source.rename(source.with_name(f"{self.path.stem}.danificado-{stamp}.sqlite3{suffix}"))
        self.recovered_from = self.path.with_name(f"{self.path.stem}.danificado-{stamp}.sqlite3")
        if self.automatic_copy.exists():
            self.path.write_bytes(self.automatic_copy.read_bytes())

    @property
    def automatic_copy(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.copia.sqlite3")

    def refresh_automatic_copy(self, max_age: float = 86400) -> bool:
        """Mantém uma cópia íntegra recente, usada se o banco for danificado."""
        copy = self.automatic_copy
        if copy.exists() and now() - copy.stat().st_mtime < max_age:
            return False
        self.copy_to(copy)
        return True

    def copy_to(self, destination: Path) -> None:
        temporary = destination.with_name(destination.name + ".parcial")
        temporary.unlink(missing_ok=True)
        target = sqlite3.connect(temporary)
        try:
            self.connection.backup(target)
            # Uma cópia sem WAL cabe em um único arquivo.
            target.execute("PRAGMA journal_mode = DELETE")
        finally:
            target.close()
        temporary.chmod(0o600)
        temporary.replace(destination)

    def close(self) -> None:
        self.connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        if self.connection.in_transaction:
            yield self.connection
            return
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield self.connection
        except BaseException:
            self.connection.rollback()
            raise
        self.connection.commit()

    # Leitura

    def get(self, note_id: str) -> Note:
        row = self.connection.execute(f"{SELECT} WHERE id = ?", (note_id,)).fetchone()
        if row is None:
            raise NoteNotFoundError(note_id)
        return _note(row)

    def find(self, note_id: str) -> Note | None:
        try:
            return self.get(note_id)
        except NoteNotFoundError:
            return None

    def all(self) -> list[Note]:
        return [_note(row) for row in self.connection.execute(f"{SELECT} ORDER BY updated_at DESC")]

    def visible(self) -> list[Note]:
        """Notas abertas na área de trabalho ou em janelas."""
        return [
            _note(row)
            for row in self.connection.execute(
                f"{SELECT} WHERE is_open AND NOT is_archived AND NOT is_deleted ORDER BY created_at"
            )
        ]

    def tags(self) -> list[tuple[str, int]]:
        return [
            tuple(row)
            for row in self.connection.execute(
                """SELECT tags.name, COUNT(*) FROM tags
                JOIN note_tags ON tags.id = note_tags.tag_id
                JOIN notes ON notes.id = note_tags.note_id
                WHERE NOT notes.is_deleted GROUP BY tags.id ORDER BY tags.name COLLATE NOCASE"""
            )
        ]

    # Escrita

    def insert(self, note: Note) -> Note:
        values = note.to_dict()
        clean_changes(values)
        marks = ", ".join("?" for _ in COLUMNS)
        with self.transaction() as connection:
            connection.execute(
                f"INSERT INTO notes({', '.join(COLUMNS)}) VALUES({marks})",
                [_encode(name, values[name]) for name in COLUMNS],
            )
            self._write_tags(note.id, note.tags)
            connection.execute(
                "INSERT INTO note_revisions(note_id, seq, created_at, snapshot) VALUES(?, 0, ?, ?)",
                (note.id, now(), _dump(note.snapshot())),
            )
        return self.get(note.id)

    def update(self, note_id: str, changes: dict[str, Any], *, touch: bool = True) -> Note:
        changes = clean_changes(changes)
        changes.pop("id", None)
        with self.transaction():
            before = self.get(note_id)
            changed = {
                name: value for name, value in changes.items() if getattr(before, name) != value
            }
            if not changed:
                return before
            if touch and "updated_at" not in changed and EDIT_FIELDS & changed.keys():
                changed["updated_at"] = now()
            self._write(note_id, changed)
            after = self.get(note_id)
            if any(name in changed for name in REVISION_FIELDS):
                self._record_revision(after, sorted(changed.keys() & set(REVISION_FIELDS)))
        return after

    def _write(self, note_id: str, changes: dict[str, Any]) -> None:
        columns = [name for name in changes if name != "tags"]
        if columns:
            self.connection.execute(
                f"UPDATE notes SET {', '.join(f'{name} = ?' for name in columns)} WHERE id = ?",
                [*(_encode(name, changes[name]) for name in columns), note_id],
            )
        if "tags" in changes:
            self._write_tags(note_id, changes["tags"])

    def _write_tags(self, note_id: str, names: Iterable[str]) -> None:
        connection = self.connection
        connection.execute("DELETE FROM note_tags WHERE note_id = ?", (note_id,))
        for name in names:
            connection.execute("INSERT OR IGNORE INTO tags(name) VALUES(?)", (name,))
            connection.execute(
                "INSERT OR IGNORE INTO note_tags SELECT ?, id FROM tags WHERE name = ?",
                (note_id, name),
            )
        connection.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM note_tags)")

    def rename_tag(self, old: str, new: str) -> None:
        with self.transaction() as connection:
            # A comparação é a do próprio índice, que ignora a caixa só em letras sem acento.
            same = connection.execute("SELECT ? = ? COLLATE NOCASE", (old, new)).fetchone()[0]
            if same:
                connection.execute("UPDATE tags SET name = ? WHERE name = ?", (new, old))
                return
            for note in self.all():
                if old in note.tags:
                    names = [new if name == old else name for name in note.tags]
                    self.update(note.id, {"tags": [name for name in names if name]}, touch=False)

    def purge(self, note_ids: Iterable[str]) -> None:
        """Exclui definitivamente; só notas que já estão na lixeira."""
        with self.transaction() as connection:
            connection.executemany(
                "DELETE FROM notes WHERE id = ? AND is_deleted", [(item,) for item in note_ids]
            )
            connection.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM note_tags)")

    # Histórico

    def _record_revision(self, note: Note, changed: list[str]) -> None:
        connection = self.connection
        current = self._sequence(note.id)
        connection.execute(
            "DELETE FROM note_revisions WHERE note_id = ? AND seq > ?", (note.id, current)
        )
        last = connection.execute(
            "SELECT created_at, changed FROM note_revisions WHERE note_id = ? AND seq = ?",
            (note.id, current),
        ).fetchone()
        label, snapshot = ",".join(changed), _dump(note.snapshot())
        # Digitação contínua no mesmo campo vira um único passo de desfazer.
        if last and last["changed"] == label and 0 <= now() - last["created_at"] < COALESCE_SECONDS:
            connection.execute(
                "UPDATE note_revisions SET snapshot = ? WHERE note_id = ? AND seq = ?",
                (snapshot, note.id, current),
            )
            return
        connection.execute(
            "INSERT INTO note_revisions(note_id, seq, created_at, changed, snapshot)"
            " VALUES(?, ?, ?, ?, ?)",
            (note.id, current + 1, now(), label, snapshot),
        )
        connection.execute(
            "UPDATE notes SET revision_seq = ? WHERE id = ?", (current + 1, note.id)
        )
        connection.execute(
            "DELETE FROM note_revisions WHERE note_id = ? AND seq <= ?",
            (note.id, current + 1 - MAX_REVISIONS),
        )

    def _sequence(self, note_id: str) -> int:
        row = self.connection.execute(
            "SELECT revision_seq FROM notes WHERE id = ?", (note_id,)
        ).fetchone()
        if row is None:
            raise NoteNotFoundError(note_id)
        return row[0]

    def history_state(self, note_id: str) -> tuple[bool, bool]:
        """Indica se há o que desfazer e refazer."""
        current = self._sequence(note_id)
        low, high = self.connection.execute(
            "SELECT MIN(seq), MAX(seq) FROM note_revisions WHERE note_id = ?", (note_id,)
        ).fetchone()
        return (low is not None and low < current, high is not None and high > current)

    def undo(self, note_id: str) -> Note | None:
        return self._step(note_id, -1)

    def redo(self, note_id: str) -> Note | None:
        return self._step(note_id, 1)

    def _step(self, note_id: str, direction: int) -> Note | None:
        with self.transaction() as connection:
            target = self._sequence(note_id) + direction
            snapshot = self.revision(note_id, target)
            if snapshot is None:
                return None
            self._write(note_id, {**snapshot, "updated_at": now()})
            connection.execute(
                "UPDATE notes SET revision_seq = ? WHERE id = ?", (target, note_id)
            )
        return self.get(note_id)

    def revision(self, note_id: str, seq: int) -> dict[str, Any] | None:
        row = self.connection.execute(
            "SELECT snapshot FROM note_revisions WHERE note_id = ? AND seq = ?", (note_id, seq)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def revisions(self, note_id: str) -> list[tuple[int, float, dict[str, Any]]]:
        return [
            (row["seq"], row["created_at"], json.loads(row["snapshot"]))
            for row in self.connection.execute(
                "SELECT seq, created_at, snapshot FROM note_revisions"
                " WHERE note_id = ? ORDER BY seq DESC",
                (note_id,),
            )
        ]

    # Modelos de notas

    def templates(self) -> list[dict[str, Any]]:
        return [
            {**json.loads(row["payload"]), "id": row["id"], "name": row["name"]}
            for row in self.connection.execute("SELECT * FROM templates ORDER BY name")
        ]

    def save_template(self, name: str, payload: dict[str, Any]) -> str:
        template_id = new_id()
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO templates(id, name, payload, created_at) VALUES(?, ?, ?, ?)",
                (template_id, name, _dump(payload), now()),
            )
        return template_id

    def delete_template(self, template_id: str) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM templates WHERE id = ?", (template_id,))


def _is_corruption(error: sqlite3.Error) -> bool:
    code = getattr(error, "sqlite_errorcode", 0) & 0xFF
    return code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _encode(name: str, value: Any) -> Any:
    if name == "data":
        return _dump(value)
    return int(value) if name in BOOLEAN_COLUMNS else value


def _note(row: sqlite3.Row) -> Note:
    values = {name: row[name] for name in COLUMNS}
    values["data"] = json.loads(values["data"])
    values["tags"] = json.loads(row["tag_names"])
    for name in BOOLEAN_COLUMNS:
        values[name] = bool(values[name])
    return Note(**values)
