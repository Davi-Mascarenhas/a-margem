"""Conversa com o GNOME Shell, simulada: nenhum teste alcança a sessão real."""

import json
import os
import subprocess
import unittest
from pathlib import Path

from base import ProfileTestCase, without_system_extension

from gi.repository import Gio, GLib

from amargem import shell

ROOT = Path(__file__).resolve().parent.parent
HELPER = "org.gnome.Shell.Extensions"


class FakeConnection:
    """Responde só pelos destinos informados, como um barramento em que os outros não existem."""

    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def signal_subscribe(self, *arguments):
        self.signal = arguments[-1]

    def call(self, name, path, interface, method, parameters, reply_type, flags, timeout,
             cancellable, finished):
        self.calls.append((name, method, flags, parameters.unpack()))
        finished(self, (name, method))

    def call_finish(self, result):
        name, method = result
        reply = self.replies.get(name, {}).get(method)
        if reply is None:
            raise GLib.Error("The name does not have an owner")
        return reply


def info(**values):
    entries = {key: GLib.Variant("d" if key == "state" else "s", value)
               for key, value in values.items()}
    return {"GetExtensionInfo": GLib.Variant("(a{sv})", (entries,)),
            "EnableExtension": GLib.Variant("(b)", (bool(values),))}


class ExtensionManagerTest(ProfileTestCase):
    def setUp(self):
        super().setUp()
        self.settings = Gio.Settings.new("org.gnome.shell") if self.has_schema() else None
        if self.settings is None:
            self.skipTest("sem o esquema do GNOME Shell")
        self.addCleanup(self.reset)
        self.reset()

    @staticmethod
    def has_schema():
        return Gio.SettingsSchemaSource.get_default().lookup("org.gnome.shell", True) is not None

    def reset(self):
        for key in ("enabled-extensions", "disabled-extensions", "disable-user-extensions"):
            self.settings.reset(key)

    def install_files(self):
        path = self.root / "data/gnome-shell/extensions" / shell.UUID
        path.mkdir(parents=True)
        (path / "metadata.json").write_text(json.dumps({"uuid": shell.UUID}))

    def status(self, connection, registered=False):
        states = []
        shell.ExtensionManager(connection).status(registered, states.append)
        self.assertEqual(len(states), 1)
        return states[0]

    def test_works_while_the_helper_service_is_not_running(self):
        connection = FakeConnection({shell.SHELL_NAME: info(state=2.0)})
        self.assertEqual(self.status(connection), "disabled")
        self.assertEqual([call[0] for call in connection.calls], [shell.SHELL_NAME])

    def test_falls_back_to_the_helper_and_lets_it_start(self):
        connection = FakeConnection({HELPER: info(state=1.0)})
        self.assertEqual(self.status(connection), "starting")
        name, _method, flags, _parameters = connection.calls[-1]
        self.assertEqual((name, flags), (HELPER, Gio.DBusCallFlags.NONE))

    def test_states_without_an_active_extension(self):
        without_system_extension(self)
        self.assertEqual(self.status(None), "unsupported")
        self.assertEqual(self.status(FakeConnection({})), "unsupported")
        self.assertEqual(self.status(FakeConnection({}), registered=True), "active")
        unknown = FakeConnection({shell.SHELL_NAME: info()})
        self.assertEqual(self.status(unknown), "missing")
        self.install_files()
        self.assertEqual(self.status(unknown), "waiting")
        shell.enable_on_login()
        self.assertEqual(self.status(unknown), "relogin")
        failed = FakeConnection({shell.SHELL_NAME: info(state=3.0, error="falhou")})
        self.assertEqual(self.status(failed), "error")

    def test_copy_replaced_during_the_session_asks_for_a_new_login(self):
        without_system_extension(self)
        self.install_files()
        path = str(self.root / "data/gnome-shell/extensions" / shell.UUID)
        for loaded in ({"path": "/antiga"}, {"path": path, "version-name": "0.0.1"}):
            failed = FakeConnection({shell.SHELL_NAME: info(state=3.0, error="falhou", **loaded)})
            self.assertEqual(self.status(failed), "outdated", loaded)
        failed = FakeConnection({shell.SHELL_NAME: info(state=3.0, error="falhou", path=path)})
        self.assertEqual(self.status(failed), "error")

    def test_detects_and_undoes_the_global_switch(self):
        self.install_files()
        self.settings.set_boolean("disable-user-extensions", True)
        self.settings.set_strv("disabled-extensions", [shell.UUID, "outra@exemplo"])
        self.settings.set_strv("enabled-extensions", ["ding@rastersoft.com"])
        connection = FakeConnection({shell.SHELL_NAME: info(state=2.0)})
        self.assertEqual(self.status(connection), "user_disabled")
        answers = []
        shell.ExtensionManager(connection, lambda: answers.append("aviso")).enable(answers.append)
        self.assertEqual(answers, [True, "aviso"])
        self.assertFalse(self.settings.get_boolean("disable-user-extensions"))
        self.assertEqual(self.settings.get_strv("disabled-extensions"), ["outra@exemplo"])
        self.assertEqual(self.settings.get_strv("enabled-extensions"),
                         ["ding@rastersoft.com", shell.UUID])

    def test_new_extension_is_left_ready_for_the_next_session(self):
        self.install_files()
        connection = FakeConnection({shell.SHELL_NAME: info()})
        answers = []
        shell.ExtensionManager(connection).enable(answers.append)
        self.assertEqual(answers, [False])
        self.assertEqual(self.status(connection), "relogin")

    def test_log_out_asks_the_session_manager_to_confirm(self):
        name = "org.gnome.SessionManager"
        connection, answers = FakeConnection({name: {"Logout": GLib.Variant("()", ())}}), []
        shell.ExtensionManager(connection).log_out(answers.append)
        self.assertEqual(connection.calls[0][::3], (name, (0,)))
        shell.ExtensionManager(FakeConnection({})).log_out(answers.append)
        self.assertEqual(answers, [True, False])

    def test_script_prepares_the_next_session(self):
        # Sem o Shell por perto, `gnome-extensions` falha como em uma extensão ainda não lida.
        environment = os.environ | {"GSETTINGS_BACKEND": "keyfile"}
        script = ROOT / "scripts/install-extension.sh"
        settings = self.root / "config/glib-2.0/settings/keyfile"
        for arguments, enabled in ((["--no-enable"], False), ([], True)):
            result = subprocess.run([script, *arguments], env=environment, capture_output=True,
                                    text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            stored = settings.read_text() if settings.exists() else ""
            self.assertEqual(shell.UUID in stored, enabled, result.stdout)


if __name__ == "__main__":
    unittest.main()
