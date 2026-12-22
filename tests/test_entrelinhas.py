import json
import os
import sqlite3
from unittest import mock

from amargem import autostart, entrelinhas, paths

from test_notebook import NotebookTestCase


class EntrelinhasTest(NotebookTestCase):
    def setUp(self):
        super().setUp()
        # Isola a detecção de uma instalação real nesta máquina.
        patcher = mock.patch.dict(
            os.environ, {"PATH": str(self.root / "bin"), "XDG_DATA_DIRS": str(self.root / "sistema")}
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def program(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\nprintf %s "$1" > "$0.aberto"\n')
        path.chmod(0o755)
        return path

    def desktop_file(self, directory, executable):
        path = directory / "applications" / "entrelinhas.desktop"
        path.parent.mkdir(parents=True)
        path.write_text(f'[Desktop Entry]\nType=Application\nName=E\nExec="{executable}" %F\n')

    def test_absent(self):
        self.assertIsNone(entrelinhas.detect())
        self.assertFalse(entrelinhas.open_file(self.root / "a.md"))
        self.assertIsNone(entrelinhas.visual_preferences())

    def test_detects_each_installation(self):
        system = self.program(self.root / "opt/entre linhas/entrelinhas")
        self.desktop_file(self.root / "sistema", system)
        self.assertEqual(entrelinhas.detect(), entrelinhas.Installation(system, "desktop"))
        in_path = self.program(self.root / "bin/entrelinhas")
        self.assertEqual(entrelinhas.detect(), entrelinhas.Installation(in_path, "path"))
        local = self.program(paths.data_home() / "entrelinhas/bin/entrelinhas")
        self.assertEqual(entrelinhas.detect(), entrelinhas.Installation(local, "local"))

    def test_orphan_shortcut_is_not_an_installation(self):
        self.desktop_file(paths.data_home(), self.root / "removido")
        self.assertIsNone(entrelinhas.detect())

    def test_continue_writing_links_note_and_document(self):
        note = self.notebook.create(title="Ideia: um/dois", body="começo")
        path = entrelinhas.continue_writing(self.notebook, note)
        self.assertEqual(path.name, "Ideia um dois.md")
        self.assertIn("começo", path.read_text())
        linked = self.notebook.get(note.id)
        self.assertEqual((linked.linked_path, linked.body), (str(path), path.read_text()))
        self.assertEqual(entrelinhas.continue_writing(self.notebook, linked), path)

    def test_a_missing_linked_file_is_replaced_by_a_new_link(self):
        original = self.root / "rascunho.md"
        original.write_text("ideia", "utf-8")
        note = self.notebook.create_linked(original)
        original.unlink()
        broken = []
        self.notebook.connect("link-broken", lambda _n, note_id: broken.append(note_id))
        path = entrelinhas.continue_writing(self.notebook, self.notebook.get(note.id))
        self.assertEqual(self.notebook.get(note.id).linked_path, str(path))
        self.assertEqual(broken, [])
        self.notebook.update(note.id, body="continua")
        self.assertEqual(path.read_text("utf-8"), "continua")
        self.notebook.update(note.id, body="mudou")
        self.assertEqual(path.read_text(), "mudou")

    def test_lists_become_documents_without_losing_their_kind(self):
        note = self.notebook.create("checklist", title="L", data={"items": [{"text": "a"}]})
        self.assertIn("- [ ] a", entrelinhas.continue_writing(self.notebook, note).read_text())
        self.assertEqual(self.notebook.get(note.id).kind, "checklist")

    def test_reads_only_visual_preferences_without_writing(self):
        path = entrelinhas.database_path()
        path.parent.mkdir(parents=True)
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE preferences(key TEXT PRIMARY KEY, value TEXT)")
        connection.execute(
            "INSERT INTO preferences VALUES('settings', ?)",
            (json.dumps({"theme": "sepia", "fontFamily": "serif", "fontSize": 20, "x": 1}),),
        )
        connection.commit()
        connection.close()
        before = path.read_bytes()
        preferences = entrelinhas.visual_preferences()
        self.assertEqual(
            preferences,
            {"theme": "dark", "default_color": "#29251F", "default_font": "serif",
             "default_font_size": 15},
        )
        self.notebook.config.update(preferences)
        self.assertEqual(path.read_bytes(), before)


class AutostartTest(NotebookTestCase):
    def test_toggle_inside_the_profile(self):
        self.assertFalse(autostart.is_enabled())
        autostart.set_enabled(True)
        self.assertTrue(paths.autostart_path().is_relative_to(self.root))
        self.assertIn("--background", paths.autostart_path().read_text())
        autostart.set_enabled(False)
        autostart.set_enabled(False)
        self.assertFalse(autostart.is_enabled())
