import sqlite3
from unittest import mock

from amargem import migrations, paths
from amargem.models import Note, new_item
from amargem.storage import NoteNotFoundError, Storage

from base import ProfileTestCase


class StorageTest(ProfileTestCase):
    def setUp(self):
        super().setUp()
        self.storage = Storage()
        self.addCleanup(lambda: self.storage.close())

    def reopen(self):
        self.storage.close()
        self.storage = Storage()
        return self.storage

    def test_uses_only_the_isolated_profile(self):
        self.assertTrue(self.storage.path.is_relative_to(self.root))
        self.assertEqual(self.storage.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(paths.data_dir().stat().st_mode & 0o777, 0o700)

    def test_note_survives_reopening(self):
        note = self.storage.insert(
            Note(kind="checklist", title="Feira", data={"items": [new_item("Maçã", True)]},
                 tags=["casa", "Mês"])
        )
        self.assertEqual(self.reopen().get(note.id), note)

    def test_committed_changes_survive_abrupt_termination(self):
        note = self.storage.insert(Note(body="antes"))
        self.storage.update(note.id, {"body": "depois"})
        # Uma segunda conexão enxerga os dados sem que a primeira tenha sido fechada.
        other = Storage()
        self.addCleanup(other.close)
        self.assertEqual(other.get(note.id).body, "depois")

    def test_geometry_is_preserved_and_is_not_an_edit(self):
        note = self.storage.insert(Note())
        place = {"x": 410, "y": 96, "width": 333, "height": 222,
                 "monitor_connector": "HDMI-1", "workspace_index": 2}
        moved = self.storage.update(note.id, place)
        self.assertEqual(moved.updated_at, note.updated_at)
        self.assertEqual(self.storage.history_state(note.id), (False, False))
        restored = self.reopen().get(note.id)
        for name, value in place.items():
            self.assertEqual(getattr(restored, name), value)

    def test_undo_and_redo(self):
        note = self.storage.insert(Note(body="um"))
        self.storage.update(note.id, {"body": "dois"})
        self.storage.update(note.id, {"color": "#DCEBD5"})
        self.assertEqual(self.storage.undo(note.id).color, "#FFF0B8")
        self.assertEqual(self.storage.undo(note.id).body, "um")
        self.assertIsNone(self.storage.undo(note.id))
        self.assertEqual(self.storage.redo(note.id).body, "dois")
        self.storage.update(note.id, {"body": "outro"})
        self.assertEqual(self.storage.history_state(note.id), (True, False))

    def test_continuous_typing_is_one_undo_step(self):
        note = self.storage.insert(Note())
        for text in ("a", "ab", "abc"):
            self.storage.update(note.id, {"body": text})
        self.assertEqual(len(self.storage.revisions(note.id)), 2)
        self.assertEqual(self.storage.undo(note.id).body, "")

    def test_history_has_a_limit(self):
        note = self.storage.insert(Note())
        with mock.patch("amargem.storage.COALESCE_SECONDS", 0), mock.patch(
            "amargem.storage.MAX_REVISIONS", 5
        ):
            for number in range(12):
                self.storage.update(note.id, {"body": str(number)})
        self.assertEqual(len(self.storage.revisions(note.id)), 5)

    def test_purge_ignores_notes_outside_the_trash(self):
        kept, trashed = self.storage.insert(Note()), self.storage.insert(Note(is_deleted=True))
        self.storage.purge([kept.id, trashed.id])
        self.assertEqual([note.id for note in self.storage.all()], [kept.id])
        with self.assertRaises(NoteNotFoundError):
            self.storage.get(trashed.id)

    def test_tags_are_unique_and_unused_ones_disappear(self):
        note = self.storage.insert(Note(tags=["Casa"]))
        self.storage.update(note.id, {"tags": ["#casa", "CASA", "dois  três"]})
        self.assertEqual(self.storage.tags(), [("Casa", 1), ("dois três", 1)])
        self.storage.rename_tag("dois três", "quatro")
        self.storage.update(note.id, {"tags": ["quatro"]})
        self.assertEqual(self.storage.tags(), [("quatro", 1)])


    def test_rename_tag_changing_only_the_case(self):
        first = self.storage.insert(Note(tags=["trabalho", "casa"]))
        second = self.storage.insert(Note(tags=["trabalho"]))
        self.storage.rename_tag("trabalho", "Trabalho")
        self.assertEqual(self.storage.get(first.id).tags, ["casa", "Trabalho"])
        self.assertEqual(self.storage.get(second.id).tags, ["Trabalho"])
        # Para o SQLite, letras acentuadas em caixas diferentes são nomes distintos.
        self.storage.update(first.id, {"tags": ["são"]})
        self.storage.update(second.id, {"tags": ["sÃo"]})
        self.storage.rename_tag("são", "SÃO")
        self.assertEqual(len(self.storage.tags()), 1)
    def test_rejects_invalid_values_without_partial_writes(self):
        note = self.storage.insert(Note(title="ok"))
        for changes in ({"title": "x", "color": "vermelho"}, {"kind": "exe"}, {"inexistente": 1}):
            with self.assertRaises(ValueError):
                self.storage.update(note.id, changes)
        self.assertEqual(self.storage.get(note.id).title, "ok")

    def test_failed_transaction_rolls_back(self):
        note = self.storage.insert(Note(title="ok"))
        with self.assertRaises(RuntimeError), self.storage.transaction():
            self.storage.update(note.id, {"title": "perdido"})
            raise RuntimeError
        self.assertEqual(self.storage.get(note.id).title, "ok")

    def test_corrupted_database_is_kept_and_recovered_from_copy(self):
        note = self.storage.insert(Note(title="importante"))
        self.assertTrue(self.storage.refresh_automatic_copy())
        self.assertFalse(self.storage.refresh_automatic_copy())
        self.storage.close()
        for suffix in ("-wal", "-shm"):
            paths.database_path().with_name("notas.sqlite3" + suffix).unlink(missing_ok=True)
        paths.database_path().write_bytes(b"isto nao e um banco" * 400)
        self.storage = Storage()
        self.assertEqual(self.storage.get(note.id).title, "importante")
        self.assertTrue(self.storage.recovered_from.exists())


class MigrationTest(ProfileTestCase):
    def old_database(self, version):
        connection = sqlite3.connect(paths.database_path())
        connection.execute("CREATE TABLE schema_version(version INTEGER NOT NULL)")
        for script in migrations.MIGRATIONS[:version]:
            connection.executescript(script)
        connection.execute("INSERT INTO schema_version VALUES(?)", (version,))
        connection.execute(
            "INSERT INTO notes(id, kind, title, body, color, style, width, height,"
            " created_at, updated_at) VALUES('n1','text','Antiga','conteúdo','#FFF0B8','paper',"
            "250, 200, 10, 20)"
        )
        connection.commit()
        connection.close()

    def test_every_previous_version_keeps_the_notes(self):
        for version in range(1, migrations.SCHEMA_VERSION):
            with self.subTest(version=version):
                for item in paths.data_dir().glob("notas*"):
                    item.unlink()
                self.old_database(version)
                storage = Storage()
                note = storage.get("n1")
                self.assertEqual((note.title, note.body, note.updated_at), ("Antiga", "conteúdo", 20))
                self.assertEqual(
                    migrations.current_version(storage.connection), migrations.SCHEMA_VERSION
                )
                if version == 1:
                    storage.update("n1", {"body": "novo"})
                    self.assertEqual(storage.undo("n1").body, "conteúdo")
                storage.close()
                self.assertEqual(len(list(paths.data_dir().glob("*antes-da-v*"))), 1)

    def test_failed_migration_leaves_previous_schema(self):
        self.old_database(1)
        broken = (migrations.NOTES, "ALTER TABLE notes ADD COLUMN extra TEXT; SELECT erro;")
        with mock.patch.object(migrations, "MIGRATIONS", broken), mock.patch.object(
            migrations, "SCHEMA_VERSION", 2
        ), self.assertRaises(sqlite3.OperationalError):
            Storage()
        connection = sqlite3.connect(paths.database_path())
        self.addCleanup(connection.close)
        columns = [row[1] for row in connection.execute("PRAGMA table_info(notes)")]
        self.assertNotIn("extra", columns)

    def test_refuses_database_from_a_newer_version(self):
        self.old_database(1)
        connection = sqlite3.connect(paths.database_path())
        connection.execute("INSERT INTO schema_version VALUES(999)")
        connection.commit()
        connection.close()
        with self.assertRaises(migrations.NewerSchemaError):
            Storage()
        self.assertTrue(paths.database_path().exists())
