"""Decisão de quando recorrer às janelas, sem registrar o aplicativo no D-Bus."""

import os
import sqlite3
import sys
from types import SimpleNamespace
from unittest import mock

import base  # noqa: F401  Precisa vir antes do GTK.
from test_notebook import NotebookTestCase

from amargem import __main__, app, autostart


class FakeWindow:
    def __init__(self, is_fallback):
        self.is_fallback = is_fallback
        self.present = self.destroy = lambda: None


class WindowTestCase(NotebookTestCase):
    def setUp(self):
        super().setUp()
        self.app = app.Application()
        self.app.notebook = self.notebook
        self.app.service = SimpleNamespace(shell_active=True, windows_changed=lambda: None)
        self.app.lock = SimpleNamespace(active=False)
        self.app._create_window = self.create_window
        # O temporizador é controlado pelos testes.
        for name, value in (("timeout_add", lambda *_args: 7), ("source_remove", lambda _s: None)):
            patcher = mock.patch.object(app.GLib, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.notes = [self.notebook.create() for _index in range(3)]

    def create_window(self, note_id):
        window = FakeWindow(not self.app.shell_active)
        self.app.note_windows[note_id] = window
        return window

    def shell(self, active):
        self.app.service.shell_active = active
        self.app._shell_changed(active)

    def lock(self, active):
        self.app.lock.active = active
        self.app._lock_changed()


class FallbackTest(WindowTestCase):
    def test_locking_the_screen_opens_no_windows(self):
        self.shell(False)
        self.lock(True)
        self.app._shell_did_not_answer()
        self.assertEqual(self.app.note_windows, {})
        self.lock(False)
        self.app.sync_windows()
        self.assertEqual(self.app.note_windows, {})
        self.shell(True)
        self.assertEqual((self.app.note_windows, self.app._fallback_source), ({}, 0))

    def test_window_being_edited_survives_the_lock(self):
        window = self.create_window(self.notes[0].id)
        self.lock(True)
        self.shell(False)
        self.app._shell_did_not_answer()
        self.lock(False)
        self.shell(True)
        self.assertEqual(self.app.note_windows, {self.notes[0].id: window})

    def test_windows_replace_an_extension_that_does_not_return(self):
        self.shell(False)
        self.assertEqual(self.app.note_windows, {})
        self.app._shell_did_not_answer()
        self.assertEqual(len(self.app.note_windows), 3)
        # Bloquear sem a extensão mantém as janelas que já existiam.
        self.lock(True)
        self.app.sync_windows()
        self.assertEqual(len(self.app.note_windows), 3)
        self.lock(False)
        self.shell(True)
        self.assertEqual(self.app.note_windows, {})

    def test_hiding_notes_works_while_waiting(self):
        self.shell(False)
        self.app._shell_did_not_answer()
        self.lock(True)
        self.notebook.config["notes_hidden"] = True
        self.app.sync_windows(hiding=True)
        self.assertEqual(self.app.note_windows, {})


class EditTest(WindowTestCase):
    """Clicar em uma nota no mural leva à própria nota, e não a uma janela à parte."""

    def setUp(self):
        super().setUp()
        self.focused = []
        self.app.service.focus_note = self.focused.append
        self.app.open_note = mock.Mock()

    def test_desktop_note_is_focused_where_it_lives(self):
        note = self.notes[0]
        self.notebook.update(note.id, is_open=False, is_collapsed=True)
        self.create_window(note.id)
        before = self.notebook.get(note.id).updated_at
        self.app.edit_note(note.id)
        self.assertEqual(self.focused, [note.id])
        self.assertEqual(self.app.note_windows, {})
        self.app.open_note.assert_not_called()
        note = self.notebook.get(note.id)
        self.assertEqual((note.is_open, note.is_collapsed, note.updated_at), (True, False, before))

    def test_windows_are_only_for_who_lives_in_them(self):
        floating = self.notebook.create(display_mode="floating")
        self.app.edit_note(floating.id)
        self.app.service.shell_active = False
        self.app.edit_note(self.notes[0].id)
        self.assertEqual(self.app.open_note.mock_calls,
                         [mock.call(floating.id), mock.call(self.notes[0].id)])
        self.assertEqual(self.focused, [])


class QuitTest(NotebookTestCase):
    def setUp(self):
        super().setUp()
        self.app = app.Application()
        self.app.notebook = self.notebook
        self.app.quit = mock.Mock()

    def test_everything_returns_after_quitting(self):
        autostart.set_enabled(True)
        entry = autostart.paths.autostart_path().read_bytes()
        notes = [self.notebook.create(display_mode=mode) for mode in ("desktop", "floating", "above")]
        self.notebook.edit(notes[0].id, body="digitado agora")
        self.app.central = mock.Mock()
        self.app.quit_safely()
        self.app.quit.assert_called_once_with()
        self.app.central.remember_size.assert_called_once_with()

        reopened = self.reopen()
        self.assertEqual({note.id for note in reopened.visible()}, {note.id for note in notes})
        self.assertEqual(reopened.get(notes[0].id).body, "digitado agora")
        self.assertFalse(reopened.config["notes_hidden"])
        self.assertEqual(autostart.paths.autostart_path().read_bytes(), entry)

    def test_update_saves_everything_and_starts_again(self):
        self.app.run = mock.Mock(return_value=0)
        note = self.notebook.create()
        self.notebook.edit(note.id, body="digitado agora")
        with mock.patch.dict(os.environ), mock.patch.object(app, "Application", lambda: self.app), \
                mock.patch.object(os, "execv") as execv, \
                mock.patch.object(sys, "argv", ["/usr/bin/a-margem", "--background"]):
            __main__.main()
            execv.assert_not_called()  # Encerrar normalmente não reabre nada.
            self.app._restart_updated(SimpleNamespace(version="9.0.0"))
            self.app.quit.assert_called_once_with()
            __main__.main()
            execv.assert_called_once_with(sys.executable, [sys.executable, "/usr/bin/a-margem"])
            self.assertEqual(os.environ[app.UPDATED], "9.0.0")
        self.assertEqual(self.reopen().get(note.id).body, "digitado agora")

    def test_unsaved_text_keeps_the_application_open(self):
        note = self.notebook.create()
        self.notebook.edit(note.id, body="importante")
        self.app.central = mock.Mock()
        self.app.open_central = mock.Mock()
        with mock.patch.object(
            self.notebook.storage, "update", side_effect=sqlite3.OperationalError("disk full")
        ), self.assertLogs("amargem"):
            self.app.quit_safely()
        self.app.quit.assert_not_called()
        self.app.central.warn_unsaved.assert_called_once_with()
