"""Migrações do banco. Cada item leva o esquema da versão anterior à seguinte."""

import sqlite3
from pathlib import Path

NOTES = """
CREATE TABLE notes(
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL DEFAULT '{}',
    color TEXT NOT NULL,
    style TEXT NOT NULL,
    opacity REAL NOT NULL DEFAULT 1,
    font_family TEXT NOT NULL DEFAULT 'sans',
    font_size INTEGER NOT NULL DEFAULT 14,
    align TEXT NOT NULL DEFAULT 'left',
    display_mode TEXT NOT NULL DEFAULT 'desktop',
    is_open INTEGER NOT NULL DEFAULT 1,
    is_pinned INTEGER NOT NULL DEFAULT 0,
    is_locked INTEGER NOT NULL DEFAULT 0,
    is_collapsed INTEGER NOT NULL DEFAULT 0,
    is_favorite INTEGER NOT NULL DEFAULT 0,
    is_archived INTEGER NOT NULL DEFAULT 0,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    deleted_at REAL,
    x INTEGER NOT NULL DEFAULT -1,
    y INTEGER NOT NULL DEFAULT -1,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    monitor_connector TEXT NOT NULL DEFAULT '',
    workspace_index INTEGER NOT NULL DEFAULT -1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX notes_state ON notes(is_deleted, is_archived, updated_at);
CREATE TABLE tags(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
CREATE TABLE note_tags(
    note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY(note_id, tag_id)
) WITHOUT ROWID;
"""

REVISIONS = """
ALTER TABLE notes ADD COLUMN revision_seq INTEGER NOT NULL DEFAULT 0;
CREATE TABLE note_revisions(
    note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    created_at REAL NOT NULL,
    changed TEXT NOT NULL DEFAULT '',
    snapshot TEXT NOT NULL,
    PRIMARY KEY(note_id, seq)
) WITHOUT ROWID;
INSERT INTO note_revisions(note_id, seq, created_at, snapshot)
SELECT id, 0, updated_at, json_object(
    'title', title, 'body', body, 'data', json(data), 'color', color, 'style', style,
    'opacity', opacity, 'font_family', font_family, 'font_size', font_size, 'align', align
) FROM notes;
"""

REMINDERS = """
ALTER TABLE notes ADD COLUMN reminder_at TEXT NOT NULL DEFAULT '';
ALTER TABLE notes ADD COLUMN reminder_repeat TEXT NOT NULL DEFAULT 'none';
ALTER TABLE notes ADD COLUMN reminder_day INTEGER NOT NULL DEFAULT 0;
ALTER TABLE notes ADD COLUMN reminder_snooze TEXT NOT NULL DEFAULT '';
ALTER TABLE notes ADD COLUMN reminder_fired INTEGER NOT NULL DEFAULT 0;
"""

LINKS_AND_TEMPLATES = """
ALTER TABLE notes ADD COLUMN linked_path TEXT NOT NULL DEFAULT '';
CREATE TABLE templates(
    id TEXT PRIMARY KEY, name TEXT NOT NULL, payload TEXT NOT NULL, created_at REAL NOT NULL
);
"""

MIGRATIONS = (NOTES, REVISIONS, REMINDERS, LINKS_AND_TEMPLATES)
SCHEMA_VERSION = len(MIGRATIONS)


class NewerSchemaError(RuntimeError):
    """O banco foi criado por uma versão mais recente do aplicativo."""


def current_version(connection: sqlite3.Connection) -> int:
    connection.execute("CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL)")
    row = connection.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return row[0] or 0


def migrate(connection: sqlite3.Connection, path: Path) -> None:
    version = current_version(connection)
    if version > SCHEMA_VERSION:
        raise NewerSchemaError(f"esquema {version}, suportado até {SCHEMA_VERSION}")
    if version == SCHEMA_VERSION:
        return
    if version:
        copy = path.with_name(f"{path.stem}.antes-da-v{SCHEMA_VERSION}.sqlite3")
        with sqlite3.connect(copy) as target:
            connection.backup(target)
        target.close()
        copy.chmod(0o600)
    for number, script in enumerate(MIGRATIONS[version:], version + 1):
        # executescript só é atômico com a transação declarada dentro do próprio script.
        try:
            connection.executescript(
                f"BEGIN IMMEDIATE; {script} "
                f"INSERT INTO schema_version(version) VALUES({number}); COMMIT;"
            )
        except sqlite3.Error:
            if connection.in_transaction:
                connection.rollback()
            raise
