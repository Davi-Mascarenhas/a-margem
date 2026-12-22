"""Decisão de quando recorrer às janelas, sem registrar o aplicativo no D-Bus."""

from types import SimpleNamespace
from unittest import mock

import base  # noqa: F401  Precisa vir antes do GTK.
from test_notebook import NotebookTestCase

from amargem import app


class FakeWindow:
    def __init__(self, is_fallback):
        self.is_fallback = is_fallback
        self.present = self.destroy = lambda: None


class FallbackTest(NotebookTestCase):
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
