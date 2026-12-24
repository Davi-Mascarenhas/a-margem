import json
import sqlite3
import tempfile
from pathlib import Path
from unittest import mock

from gi.repository import Gio, GLib

from amargem import atmosphere, highlight, shell
from amargem.models import KINDS, new_item
from amargem.service import ERROR, INTERFACE, OBJECT_PATH, Service, payload

from base import without_system_extension
from test_notebook import NotebookTestCase


class ServiceTest(NotebookTestCase):
    """Usa uma conexão D-Bus ponto a ponto real, sem depender do barramento da sessão."""

    def setUp(self):
        super().setUp()
        self.opened, self.shell_states, self.signals = [], [], []
        self.windows = {}
        self.service = Service(
            self.notebook,
            open_central=lambda: self.opened.append("central"),
            open_note=self.opened.append,
            edit_note=lambda note_id: self.opened.append(note_id) or "/janela",
            list_windows=lambda: self.windows,
            shell_changed=self.shell_states.append,
            quit_app=lambda: self.opened.append("quit"),
            can_send=lambda: True,
            send_note=lambda note_id, done: self.sent.append((note_id, done)),
        )
        self.sent = []
        socket = Path(tempfile.mkdtemp(dir=self.root)) / "bus"
        self.server = Gio.DBusServer.new_sync(
            f"unix:path={socket}", Gio.DBusServerFlags.NONE, Gio.dbus_generate_guid(), None, None
        )
        self.server.connect("new-connection", self.connected)
        self.server.start()
        self.client = None
        Gio.DBusConnection.new_for_address(
            self.server.get_client_address(), Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT,
            None, None, self.ready,
        )
        self.wait(lambda: self.client and self.service.connection)
        self.client.signal_subscribe(
            None, INTERFACE, None, OBJECT_PATH, None, Gio.DBusSignalFlags.NONE,
            lambda *args: self.signals.append((args[4], args[5].unpack())),
        )
        self.addCleanup(self.disconnect)

    def connected(self, _server, connection):
        self.service.export(connection, own_name=False)
        return True

    def ready(self, _source, result):
        self.client = Gio.DBusConnection.new_for_address_finish(result)

    def disconnect(self):
        self.service.close()
        try:
            self.client.close_sync()
        except GLib.Error:
            pass  # O outro lado já tinha fechado a conexão.
        self.server.stop()

    def wait(self, condition):
        context = GLib.MainContext.default()
        expired = []
        source = GLib.timeout_add(3000, lambda: expired.append(True))
        while not condition():
            self.assertFalse(expired, "tempo esgotado")
            context.iteration(True)
        if not expired:
            GLib.source_remove(source)

    def call(self, method, signature="", *values):
        answers = []
        self.client.call(
            None, OBJECT_PATH, INTERFACE, method,
            GLib.Variant(signature, values) if signature else None, None,
            Gio.DBusCallFlags.NONE, 3000, None, lambda _c, result: answers.append(result),
        )
        self.wait(lambda: answers)
        return self.client.call_finish(answers[0]).unpack()

    def register(self):
        self.call("RegisterShell", "(s)", json.dumps({"version": "51"}))
        self.signals.clear()

    def test_create_update_move_and_list(self):
        self.register()
        (note_id,) = self.call("CreateNote", "(s)", json.dumps({"kind": "text", "title": "Oi"}))
        self.call("UpdateNote", "(ss)", note_id, json.dumps({"body": "do shell"}))
        self.call("MoveNote", "(siisi)", note_id, 40, 60, "eDP-1", 1)
        self.call("ResizeNote", "(sii)", note_id, 300, 5)
        (text,) = self.call("ListNotes", "(s)", "visible")
        note = json.loads(text)[0]
        self.assertEqual(
            (note["body"], note["x"], note["y"], note["monitor_connector"], note["workspace_index"],
             note["width"], note["height"]),
            ("do shell", 40, 60, "eDP-1", 1, 300, 90),
        )
        self.wait(lambda: len(self.signals) >= 4)
        self.assertEqual({name for name, _values in self.signals}, {"NoteUpdated"})

    def test_external_text_respects_the_limit(self):
        (note_id,) = self.call("CreateNoteFromExternal", "(sss)", "a" * 1200, "T", "Entrelinhas")
        self.assertEqual(self.notebook.get(note_id).body, "a" * 1200)
        with self.assertRaises(GLib.Error) as refused:
            self.call("CreateNoteFromExternal", "(sss)", "a" * 1201, "T", "Entrelinhas")
        self.assertEqual(Gio.DBusError.get_remote_error(refused.exception), f"{ERROR}.TooLong")
        self.assertIn("1.201", refused.exception.message)
        self.assertEqual(len(self.notebook.query()), 1)

    def test_sending_answers_only_when_it_finishes(self):
        note = self.notebook.create(body="ideia")
        answers = []
        self.client.call(
            None, OBJECT_PATH, INTERFACE, "SendToEntrelinhas", GLib.Variant("(s)", (note.id,)),
            None, Gio.DBusCallFlags.NONE, 3000, None, lambda _c, result: answers.append(result))
        self.wait(lambda: self.sent)
        self.call("GetSettings")
        self.assertEqual(answers, [])
        self.assertEqual(self.sent[0][0], note.id)
        self.sent[0][1]("opened")
        self.wait(lambda: answers)
        self.assertEqual(self.client.call_finish(answers[0]).unpack(), ("opened",))
        with self.assertRaises(GLib.Error):
            self.call("SendToEntrelinhas", "(s)", "inexistente")

    def test_atmosphere_reaches_the_notes_that_follow_it(self):
        self.register()
        following = self.notebook.create(style="atmosphere")
        self.notebook.create(style="paper")
        self.wait(lambda: len(self.signals) == 2)
        self.signals.clear()
        self.addCleanup(atmosphere.set_current, "light")
        atmosphere.set_current("sepia")
        self.service.atmosphere_changed()
        self.wait(lambda: len(self.signals) == 2)
        settings = json.loads(self.signals[0][1][0])
        self.assertEqual((settings["accent"], settings["can_send"]), ("#BE9A69", True))
        name, (note_id, text) = self.signals[1]
        self.assertEqual((name, note_id), ("NoteUpdated", following.id))
        self.assertEqual(json.loads(text)["look"]["background"], "#332E27")

    def test_checklist_reminder_trash_and_undo(self):
        note = self.notebook.create("checklist", data={"items": [new_item("a")]})
        self.call("ToggleItem", "(ss)", note.id, note.data["items"][0]["id"])
        self.assertTrue(self.notebook.get(note.id).data["items"][0]["done"])
        self.call("Undo", "(s)", note.id)
        self.assertFalse(self.notebook.get(note.id).data["items"][0]["done"])
        self.call("SnoozeReminder", "(si)", note.id, 5)
        self.assertTrue(self.notebook.get(note.id).reminder_snooze)
        self.call("FinishReminder", "(s)", note.id)
        self.assertFalse(self.notebook.get(note.id).reminder_due)
        self.call("TrashNote", "(s)", note.id)
        self.assertTrue(self.notebook.get(note.id).is_deleted)

    def test_visibility_and_settings_signals(self):
        self.assertEqual(self.call("ToggleNotesVisible"), (False,))
        self.wait(lambda: len(self.signals) >= 2)
        self.assertIn(("VisibilityChanged", (False,)), self.signals)
        self.assertTrue(json.loads(self.call("GetSettings")[0])["notes_hidden"])
        self.call("SetNotesVisible", "(b)", True)
        self.assertFalse(self.notebook.config["notes_hidden"])

    def test_external_text_and_navigation(self):
        (note_id,) = self.call("CreateNoteFromExternal", "(sss)", "trecho", "Título", "Entrelinhas")
        note = self.notebook.get(note_id)
        self.assertEqual((note.body, note.title, note.tags), ("trecho", "Título", ["Entrelinhas"]))
        self.call("CreateNoteFromClipboard", "(s)", "copiado")
        self.call("OpenCentral")
        self.call("OpenNote", "(s)", note_id)
        self.assertEqual(self.opened, ["central", note_id])

    def test_quit_answers_before_leaving(self):
        with mock.patch("amargem.service.GLib.idle_add") as later:
            self.assertEqual(self.call("Quit"), ())
        self.assertEqual(self.opened, [])
        self.assertEqual(later.call_args.args[0](), GLib.SOURCE_REMOVE)
        self.assertEqual(self.opened, ["quit"])

    def test_errors_do_not_leak_content_or_change_notes(self):
        note = self.notebook.create(title="segredo")
        for method, signature, values, name in (
            ("GetNote", "(s)", ("nada",), "NotFound"),
            ("UpdateNote", "(ss)", (note.id, '{"color": "x"}'), "Invalid"),
            ("UpdateNote", "(ss)", (note.id, '{"linked_path": "/etc/passwd"}'), "Invalid"),
            ("UpdateNote", "(ss)", (note.id, "nada"), "Invalid"),
            ("CreateNoteFromClipboard", "(s)", ("  ",), "Invalid"),
        ):
            with self.subTest(method=method, values=values), self.assertRaises(GLib.Error) as caught:
                self.call(method, signature, *values)
            self.assertEqual(Gio.dbus_error_get_remote_error(caught.exception), f"{ERROR}.{name}")
            self.assertNotIn("segredo", caught.exception.message)

    def test_text_from_the_extension_survives_a_failed_save(self):
        note = self.notebook.create(body="antes")
        with mock.patch.object(
            self.notebook.storage, "update", side_effect=sqlite3.OperationalError("disk full")
        ), self.assertLogs("amargem"), self.assertRaises(GLib.Error) as caught:
            self.call("UpdateNote", "(ss)", note.id, json.dumps({"body": "digitado"}))
        self.assertEqual(Gio.dbus_error_get_remote_error(caught.exception), f"{ERROR}.Failed")
        self.assertEqual(self.notebook.get(note.id).body, "digitado")
        self.assertEqual(self.notebook.storage.get(note.id).body, "antes")
        self.assertTrue(self.notebook.flush())
        self.assertEqual(self.notebook.storage.get(note.id).body, "digitado")

    def test_without_extension_no_content_is_broadcast(self):
        self.notebook.create(body="privado")
        self.call("GetSettings")
        self.assertEqual(self.signals, [])
        self.assertFalse(self.service.shell_active)

    def test_registration_reaches_the_application(self):
        self.register()
        self.assertEqual(self.shell_states, [True])
        self.windows = {"/janela/1": {"id": "x", "above": True}}
        self.service.windows_changed()
        self.wait(lambda: self.signals)
        self.assertEqual(json.loads(self.signals[0][1][0]), self.windows)


class PayloadTest(NotebookTestCase):
    def test_every_kind_can_be_drawn(self):
        for kind in KINDS:
            note = self.notebook.create(kind, body="x = 1")
            result = payload(note)
            self.assertEqual(json.loads(json.dumps(result))["kind"], kind)
            self.assertIn("ink", result["look"])
        self.assertIn(highlight.COLORS["light"]["number"], payload(
            self.notebook.create("code", body="x = 1", color="#FFF0B8",
                                 data={"language": "python"}))["markup"])


class ExtensionFallbackTest(NotebookTestCase):
    def test_absent_extension_and_shell(self):
        without_system_extension(self)
        self.assertIsNone(shell.installed_extension())
        self.assertIsNone(shell.shortcut_settings())
        states = []
        shell.ExtensionManager(None).status(False, states.append)
        shell.ExtensionManager(None).status(True, states.append)
        shell.ExtensionManager(None).enable(states.append)
        self.assertEqual(states, ["unsupported", "active", False])
