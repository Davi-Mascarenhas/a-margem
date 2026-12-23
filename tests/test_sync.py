"""Contrato com o Entrelinhas: leitura tolerante, escrita atômica e ausência de eco."""

import fcntl
import json
import os
from unittest import mock

from amargem import APP_ID, __version__, paths, sync
from amargem.config import Config
from amargem.sync import PEER_ID, Sync, SyncError

from base import ProfileTestCase
from test_notebook import run_loop

SHARED = {"version": 1, "syncEnabled": True, "theme": "sepia", "fontFamily": "serif",
          "fontSize": 19, "cursor": "block"}


class SyncTestCase(ProfileTestCase):
    def setUp(self):
        super().setUp()
        self.config = Config()
        self.path = paths.sync_path()
        self.dark = False

    def open(self, **options):
        result = Sync(self.config, lambda: self.dark)
        self.addCleanup(result.close)
        result.start(**options)
        return result

    def write(self, value, **changes):
        """Grava como o Entrelinhas faria: em um temporário trocado de uma vez."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = value if isinstance(value, str) else json.dumps({**value, **changes})
        temporary = self.path.with_name(".entrelinhas-novo")
        temporary.write_text(content, "utf-8")
        os.replace(temporary, self.path)

    def read(self):
        return json.loads(self.path.read_text("utf-8"))


class ReadingTest(SyncTestCase):
    def test_follows_the_configuration_directory(self):
        self.assertEqual(self.path, self.root / "config/entrelinhas-amargem/sync.json")

    def test_absent_file_means_off_and_nothing_is_created(self):
        opened = self.open(watch=False)
        self.assertFalse(opened.enabled)
        self.config["theme"] = "dark"
        run_loop(0.25)
        self.assertFalse(self.path.parent.exists())

    def test_values_arrive_when_the_application_starts(self):
        self.write(SHARED)
        opened = self.open()
        self.assertTrue(opened.enabled)
        self.assertFalse(opened.peer)
        self.assertEqual(
            [self.config[name] for name in sync.FIELDS], ["sepia", "serif", 14, "block"])

    def test_companion_found_later_brings_what_was_already_there(self):
        opened = self.open(watch=False)
        self.write(SHARED)
        run_loop(0.25)
        self.assertFalse(opened.enabled)
        opened.watch()
        self.assertTrue(opened.enabled)
        self.assertEqual(self.config["theme"], "sepia")

    def test_disabled_sync_changes_nothing(self):
        self.write(SHARED, syncEnabled=False)
        before = self.path.read_bytes()
        self.assertFalse(self.open().enabled)
        self.assertEqual(self.config["theme"], "system")
        self.config["theme"] = "tide"
        run_loop(0.25)
        self.assertEqual(self.path.read_bytes(), before)

    def test_damaged_files_are_tolerated_and_never_overwritten_alone(self):
        for content in ("", "{", "[]", "null", '{"syncEnabled": true}', '{"version": "1"}',
                        '{"version": true}', "\0", "[" * 5000, "x" * (sync.MAX_BYTES + 1)):
            with self.subTest(content=content[:20]):
                self.write(content)
                opened = self.open()
                self.assertEqual((opened.enabled, opened.problem), (False, "invalid"))
                self.config["theme"] = "tide" if self.config["theme"] == "dark" else "dark"
                run_loop(0.2)
                self.assertEqual(self.path.read_text("utf-8"), content)

    def test_invalid_field_does_not_discard_the_others(self):
        self.write(SHARED, theme="neon", fontSize="grande", cursor="hidden")
        self.open()
        self.assertEqual((self.config["theme"], self.config["default_font"],
                          self.config["default_font_size"], self.config["cursor"]),
                         ("system", "serif", 14, "thin"))
        self.assertEqual(self.read()["theme"], "neon")

    def test_newer_format_is_left_alone(self):
        self.write(SHARED, version=2)
        before = self.path.read_bytes()
        opened = self.open()
        self.assertEqual((opened.enabled, opened.problem), (False, "newer"))
        with self.assertRaises(SyncError) as refused:
            opened.enable()
        self.assertEqual(refused.exception.reason, "newer")
        self.assertEqual(self.path.read_bytes(), before)


class WritingTest(SyncTestCase):
    def test_enabling_creates_a_private_complete_file(self):
        self.config.update({"theme": "tide", "default_font": "mono", "default_font_size": 15})
        self.open().enable()
        self.assertEqual(self.read(), {
            "version": 1, "syncEnabled": True, "theme": "tide", "fontFamily": "mono",
            "fontSize": 20, "cursor": "thin",
            "apps": {APP_ID: {"version": __version__, "protocol": 1}},
        })
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    def test_import_prevails_and_keeps_its_exact_values(self):
        self.open().enable({"theme": "carmine", "fontSize": 18, "cursor": "hidden"})
        self.assertEqual((self.config["theme"], self.config["default_font_size"]), ("carmine", 14))
        saved = self.read()
        # 14 aqui equivale a 19 lá; regravar 19 mudaria a escolha feita no Entrelinhas.
        self.assertEqual((saved["fontSize"], saved["cursor"]), (18, "hidden"))

    def test_unknown_fields_survive(self):
        self.write(SHARED, accentHue=12, apps={PEER_ID: {"version": "9", "x": [1]}, "outro": 1})
        opened = self.open()
        self.assertTrue(opened.peer)
        self.config["theme"] = "pride"
        run_loop(0.3)
        saved = self.read()
        self.assertEqual((saved["theme"], saved["accentHue"]), ("pride", 12))
        self.assertEqual(saved["apps"][PEER_ID], {"version": "9", "x": [1]})
        self.assertEqual(saved["apps"]["outro"], 1)
        self.assertIn(APP_ID, saved["apps"])

    def test_only_the_changed_field_is_written(self):
        self.write(SHARED, fontSize=18)
        self.open()
        # O outro lado muda a fonte sem que este processo tenha lido ainda.
        self.write(SHARED, fontSize=18, fontFamily="mono")
        self.config["theme"] = "dark"
        run_loop(0.4)
        saved = self.read()
        self.assertEqual((saved["theme"], saved["fontFamily"], saved["fontSize"]),
                         ("dark", "mono", 18))
        self.assertEqual(self.config["default_font"], "mono")

    def test_turning_off_keeps_the_look_on_both_sides(self):
        self.write(SHARED)
        opened = self.open()
        opened.disable()
        self.assertFalse(opened.enabled)
        self.assertEqual((self.read()["syncEnabled"], self.read()["theme"]), (False, "sepia"))
        self.assertEqual(self.config["theme"], "sepia")

    def test_explicit_choice_recovers_a_damaged_file_keeping_a_copy(self):
        self.write("{quebrado")
        self.open().enable()
        self.assertTrue(self.read()["syncEnabled"])
        self.assertEqual(self.path.with_name("sync.json.invalido").read_text(), "{quebrado")

    def test_failed_write_leaves_the_previous_file_and_is_retried(self):
        self.write(SHARED)
        self.open()
        with mock.patch.object(sync, "RETRY_DELAY", 100), \
                mock.patch.object(sync, "write_text", side_effect=OSError("disco cheio")):
            self.config["theme"] = "tide"
            run_loop(0.2)
            self.assertEqual(self.read()["theme"], "sepia")
        run_loop(0.25)
        self.assertEqual(self.read()["theme"], "tide")

    def test_a_held_lock_delays_the_change_without_losing_it(self):
        self.write(SHARED)
        self.open()
        with mock.patch.object(sync, "RETRY_DELAY", 60), \
                mock.patch.object(sync, "LOCK_ATTEMPTS", 2), \
                self.path.with_name("sync.lock").open("a") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            self.config["theme"] = "tide"
            run_loop(0.25)
            self.assertEqual(self.read()["theme"], "sepia")
            other.close()
            run_loop(0.25)
        self.assertEqual(self.read()["theme"], "tide")

    def test_change_made_right_before_closing_is_written(self):
        self.write(SHARED)
        opened = self.open()
        self.config["theme"] = "tide"
        opened.close()
        self.assertEqual(self.read()["theme"], "tide")


class EchoTest(SyncTestCase):
    def test_a_received_change_is_not_written_back(self):
        self.write(SHARED)
        self.open()
        run_loop(0.2)
        with mock.patch.object(sync, "write_text") as write:
            for size in (18, 21, 33, 40):
                self.write(SHARED, theme="tide", fontSize=size)
                run_loop(0.2)
                self.assertEqual(self.read()["fontSize"], size)
            write.assert_not_called()
        self.assertEqual((self.config["theme"], self.config["default_font_size"]), ("tide", 30))

    def test_the_own_write_does_not_come_back_as_a_change(self):
        self.write(SHARED)
        self.open()
        seen = []
        self.config.connect(seen.append)
        # 34 não cabe no outro lado: lá vira 40, que não pode voltar como 30.
        self.config["default_font_size"] = 34
        run_loop(0.4)
        self.assertEqual(self.read()["fontSize"], 40)
        self.assertEqual((seen, self.config["default_font_size"]), (["default_font_size"], 34))

    def test_two_applications_settle(self):
        self.write(SHARED)
        first = self.open()
        other = Config()
        other.path = other.path.with_name("outro.json")
        second = Sync(other)
        self.addCleanup(second.close)
        second.start()
        writes = []
        original = sync.write_text
        with mock.patch.object(sync, "write_text",
                               lambda *args: writes.append(1) or original(*args)):
            self.config["theme"] = "pride"
            other["default_font"] = "mono"
            run_loop(0.8)
        self.assertLessEqual(len(writes), 2)
        self.assertEqual((other["theme"], self.config["default_font"]), ("pride", "mono"))
        second.disable()
        run_loop(0.3)
        self.assertFalse(first.enabled)

    def test_system_theme_is_published_as_an_atmosphere(self):
        opened = self.open()
        opened.enable()
        self.assertEqual((self.read()["theme"], self.config["theme"]), ("light", "system"))
        self.dark = True
        opened.system_changed()
        run_loop(0.4)
        self.assertEqual((self.read()["theme"], self.config["theme"]), ("dark", "system"))
        self.write(self.read(), theme="sepia")
        run_loop(0.3)
        self.assertEqual(self.config["theme"], "sepia")

    def test_deleted_file_turns_it_off_without_recreating_it(self):
        self.write(SHARED)
        opened = self.open()
        self.path.unlink()
        run_loop(0.3)
        self.assertFalse(opened.enabled)
        self.assertFalse(self.path.exists())
