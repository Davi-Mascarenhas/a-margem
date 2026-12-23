import json
import os
import sqlite3
import time
from unittest import mock

from amargem import autostart, entrelinhas, paths

from amargem.models import RECEIVE_LIMIT, TextTooLongError, clean_received

from test_notebook import NotebookTestCase, run_loop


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
        self.assertEqual(entrelinhas.visual_preferences(), {})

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

    def library(self, settings=None):
        """Banco com o esquema real do Entrelinhas."""
        path = entrelinhas.database_path()
        path.parent.mkdir(parents=True)
        with sqlite3.connect(path) as connection:
            connection.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE documents(path TEXT PRIMARY KEY, title TEXT NOT NULL, project_id TEXT,
                    updated_at INTEGER NOT NULL DEFAULT (unixepoch()));
                CREATE TABLE preferences(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            if settings is not None:
                connection.execute("INSERT INTO preferences VALUES('settings', ?)", (settings,))
        connection.close()
        return path

    def test_reads_only_visual_preferences_without_writing(self):
        path = self.library(json.dumps({
            "theme": "sepia", "fontFamily": "serif", "fontSize": 20, "cursor": "block",
            "lineHeight": 1.5, "shortcuts": {}}))
        before = path.read_bytes()
        self.assertEqual(entrelinhas.visual_preferences(), {
            "theme": "sepia", "fontFamily": "serif", "fontSize": 20, "cursor": "block"})
        self.assertEqual(path.read_bytes(), before)

    def test_unreadable_preferences_are_ignored(self):
        path = self.library("{quebrado")
        self.assertEqual(entrelinhas.visual_preferences(), {})
        path.write_bytes(b"isto nao e um banco")
        self.assertEqual(entrelinhas.visual_preferences(), {})

    def deliver(self, path, script, seconds=3):
        """Leva um documento a um Entrelinhas de teste e devolve o resultado informado."""
        program = self.root / "bin/entrelinhas"
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_text("#!/usr/bin/python3\nimport sqlite3, sys, time\n"
                           f"database = {str(entrelinhas.database_path())!r}\n"
                           "def opened():\n"
                           "    with sqlite3.connect(database) as c:\n"
                           "        c.execute('INSERT OR REPLACE INTO documents(path, title) "
                           "VALUES(?, ?)', (sys.argv[1], 't'))\n" + script)
        program.chmod(0o755)
        outcomes = []
        entrelinhas.Delivery(path, outcomes.append)
        deadline = time.monotonic() + seconds
        while not outcomes and time.monotonic() < deadline:
            run_loop(0.05)
        return outcomes

    def test_success_needs_a_confirmation_from_entrelinhas(self):
        self.library()
        path = self.root / "nota.md"
        path.write_text("oi")
        with mock.patch.object(entrelinhas, "START_TIMEOUT", 0.6), \
                mock.patch.object(entrelinhas, "HANDOVER_TIMEOUT", 0.5):
            self.assertEqual(self.deliver(path, "sys.exit(1)\n"), ["failed"])
            # Abriu a janela, mas nunca leu o documento.
            self.assertEqual(self.deliver(path, "time.sleep(1)\n"), ["unconfirmed"])
            self.assertEqual(self.deliver(path, "sys.exit(0)\n"), ["unconfirmed"])
        self.assertEqual(self.deliver(path, "opened()\ntime.sleep(1)\n"), ["opened"])
        # Já aberto em uma guia: o segundo processo entrega o pedido e termina.
        self.assertEqual(self.deliver(path, "sys.exit(0)\n"), ["opened"])

    def test_missing_program_is_a_failure(self):
        outcomes = []
        entrelinhas.Delivery(self.root / "a.md", outcomes.append)
        run_loop(0.1)
        self.assertEqual(outcomes, ["failed"])

    def test_handing_over_leaves_the_note_exactly_as_it_was(self):
        long = "palavra " * 5000
        note = self.notebook.create(title="Longa", body=long)
        before = self.notebook.get(note.id)
        path = entrelinhas.handoff_document(note)
        self.assertIn(long.strip(), path.read_text("utf-8"))
        self.assertEqual(self.notebook.get(note.id), before)
        self.assertEqual(entrelinhas.handoff_document(note), path)
        # O texto editado lá nunca é substituído por um novo envio.
        path.write_text("reescrito no Entrelinhas", "utf-8")
        second = entrelinhas.handoff_document(note)
        self.assertNotEqual(second, path)
        self.assertEqual(path.read_text("utf-8"), "reescrito no Entrelinhas")

    def test_limit_is_counted_in_code_points(self):
        self.assertEqual(RECEIVE_LIMIT, 1200)
        for unit in ("a", "ç", "日", "\U0001F642"):
            self.assertEqual(clean_received(unit * 1200), unit * 1200)
            with self.assertRaises(TextTooLongError) as refused:
                clean_received(unit * 1201)
            self.assertEqual(refused.exception.count, 1201)
        # “é” composto por dois pontos de código conta dois.
        with self.assertRaises(TextTooLongError):
            clean_received("e\u0301" * 601)
        # CRLF conta como uma quebra; as linhas vazias das pontas não contam.
        self.assertEqual(len(clean_received("\r\n" + "a\r\n" * 600 + "\r\n")), 1199)
        self.assertIn("1.201", str(refused.exception))
        for empty in ("", " \n ", "\0"):
            with self.assertRaises(ValueError):
                clean_received(empty)

    def test_received_text_is_whole_or_refused(self):
        note = self.notebook.receive("**oi** " * 100, " Capítulo ", "Entrelinhas", "markdown")
        self.assertEqual((note.kind, note.title, note.tags, note.body),
                         ("markdown", "Capítulo", ["Entrelinhas"], "**oi** " * 100))
        self.assertTrue(note.data["preview"])
        with self.assertRaises(TextTooLongError):
            self.notebook.receive("a" * 1201)
        self.assertEqual(len(self.notebook.query()), 1)


class AutostartTest(NotebookTestCase):
    def test_toggle_inside_the_profile(self):
        self.assertFalse(autostart.is_enabled())
        autostart.set_enabled(True)
        self.assertTrue(paths.autostart_path().is_relative_to(self.root))
        self.assertIn("--background", paths.autostart_path().read_text())
        autostart.set_enabled(False)
        autostart.set_enabled(False)
        self.assertFalse(autostart.is_enabled())
