import sqlite3
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from gi.repository import GLib

from amargem import images, reminders
from amargem.config import Config
from amargem.models import KINDS, STYLES, new_item
from amargem.notebook import Notebook
from amargem.palette import COLORS
from amargem.storage import Storage

from base import PNG, ProfileTestCase


def run_loop(seconds):
    loop = GLib.MainLoop()
    GLib.timeout_add(int(seconds * 1000), loop.quit)
    loop.run()


class NotebookTestCase(ProfileTestCase):
    def setUp(self):
        super().setUp()
        self.notebook = self.open()
        self.addCleanup(lambda: self.notebook.close())

    def open(self):
        return Notebook(Storage(), Config())

    def reopen(self):
        self.notebook.close()
        self.notebook = self.open()
        return self.notebook


class NotebookTest(NotebookTestCase):
    def test_new_notes_are_nearly_square_and_old_ones_keep_their_size(self):
        old = self.notebook.create(width=260, height=220)
        for kind in KINDS:
            with self.subTest(kind=kind):
                note = self.notebook.create(kind)
                self.assertLessEqual(max(note.width, note.height) / min(note.width, note.height), 1.1)
        self.notebook.edit(old.id, body="continua igual")
        reopened = self.reopen().get(old.id)
        self.assertEqual((reopened.width, reopened.height), (260, 220))

    def test_creates_every_kind_with_every_style(self):
        for kind in KINDS:
            for style in STYLES:
                note = self.notebook.create(kind, style=style)
                self.assertEqual((note.kind, note.style), (kind, style))
        self.assertEqual(len(self.reopen().query()), len(KINDS) * len(STYLES))

    def test_new_notes_follow_the_preferences(self):
        self.notebook.config.update(
            {"default_color": "#DCE9F7", "default_style": "glass", "default_mode": "floating",
             "default_font": "serif", "default_font_size": 18, "default_opacity": 0.8}
        )
        note = self.notebook.create()
        self.assertEqual(
            (note.color, note.style, note.display_mode, note.font_family, note.font_size, note.opacity),
            ("#DCE9F7", "glass", "floating", "serif", 18, 0.8),
        )

    def test_first_note_is_yellow_and_the_next_ones_vary(self):
        yellow, codes = "#FFF0B8", {code for code, _name in COLORS}
        first = self.notebook.create()
        self.assertEqual((first.color, first.style), (yellow, "paper"))
        colors = [first.color, *(self.notebook.create().color for _index in range(60))]
        self.assertTrue(set(colors) <= codes)
        self.assertGreater(len(set(colors)), 4)
        self.assertTrue(all(one != other for one, other in zip(colors, colors[1:])))

    def test_only_the_trash_does_not_count_as_a_note(self):
        first = self.notebook.create()
        self.notebook.update(first.id, is_archived=True)
        archived = self.notebook.create()
        self.assertNotEqual(archived.color, "#FFF0B8")
        for note in (first, archived):
            self.notebook.trash([note.id])
        self.assertEqual(self.notebook.create().color, "#FFF0B8")

    def test_every_way_of_creating_varies_the_color(self):
        self.notebook.create()
        file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "ideia.md"
        file.write_text("uma ideia", "utf-8")
        ways = {
            "text": lambda: self.notebook.create_from_text("ideia"),
            "link": lambda: self.notebook.create_from_text("https://gnome.org"),
            "received": lambda: self.notebook.receive("ideia", source="entrelinhas"),
            "linked": lambda: self.notebook.create_linked(file),
        }
        for name, create in ways.items():
            with self.subTest(way=name), mock.patch("random.choice", side_effect=max) as chosen:
                previous = max(self.notebook.query("all"), key=lambda note: note.created_at)
                note = create()
                chosen.assert_called_once()
                self.assertNotEqual(note.color, previous.color)

    def test_a_given_color_or_a_single_color_is_respected(self):
        first = self.notebook.create(color="#DCEBD5")
        self.assertEqual(first.color, "#DCEBD5")
        self.assertEqual(self.notebook.duplicate(first.id).color, "#DCEBD5")
        self.assertEqual(self.notebook.create_from_template("reuniao").color, "#DCE9F7")
        self.notebook.config.update({"vary_colors": False, "default_color": "#F9DFC9"})
        self.assertEqual({self.notebook.create().color for _index in range(5)}, {"#F9DFC9"})

    def test_typing_is_saved_automatically(self):
        note = self.notebook.create()
        for text in ("o", "ol", "olá"):
            self.notebook.edit(note.id, body=text)
        self.assertEqual(self.notebook.get(note.id).body, "olá")
        self.assertEqual(self.notebook.storage.get(note.id).body, "")
        run_loop(0.6)
        self.assertEqual(self.notebook.storage.get(note.id).body, "olá")

    def test_closing_flushes_pending_text(self):
        note = self.notebook.create()
        self.notebook.edit(note.id, body="quase perdido", title="t")
        self.assertEqual(self.reopen().get(note.id).body, "quase perdido")

    def test_failed_save_keeps_the_text_and_retries(self):
        note, failures = self.notebook.create(), []
        self.notebook.connect("save-failed", lambda _n, note_id: failures.append(note_id))
        self.notebook.edit(note.id, body="texto")
        with mock.patch.object(
            self.notebook.storage, "update", side_effect=sqlite3.OperationalError("disk full")
        ), self.assertLogs("amargem.notebook", "ERROR") as logs:
            self.assertFalse(self.notebook.flush())
        self.assertNotIn("texto", "".join(logs.output))
        self.assertEqual((failures, self.notebook.get(note.id).body), ([note.id], "texto"))
        self.assertTrue(self.notebook.flush())
        self.assertEqual(self.notebook.storage.get(note.id).body, "texto")

    def test_closing_is_not_deleting(self):
        note = self.notebook.create(title="fica")
        self.notebook.close_note(note.id)
        self.assertEqual(self.notebook.visible(), [])
        self.assertEqual([item.id for item in self.notebook.query()], [note.id])

    def test_trash_restore_and_purge(self):
        first, second = self.notebook.create(), self.notebook.create()
        self.notebook.trash([first.id, second.id])
        self.assertEqual(self.notebook.query(), [])
        self.assertEqual(len(self.notebook.query("trash")), 2)
        self.notebook.restore([first.id])
        self.assertIsNone(self.notebook.get(first.id).deleted_at)
        self.assertEqual(self.notebook.empty_trash(), 1)
        self.assertEqual([note.id for note in self.notebook.storage.all()], [first.id])

    def test_sections_filters_and_order(self):
        old = self.notebook.create(title="Zebra", tags=["casa"], is_favorite=True)
        new = self.notebook.create("code", title="Abacate", color="#DCEBD5")
        archived = self.notebook.create(title="Velha", is_archived=True)
        query = self.notebook.query
        self.assertEqual([n.id for n in query(sort="title")], [new.id, old.id])
        self.assertEqual([n.id for n in query("favorites")], [old.id])
        self.assertEqual([n.id for n in query("archived")], [archived.id])
        self.assertEqual([n.id for n in query(tag="casa")], [old.id])
        self.assertEqual([n.id for n in query(kind="code")], [new.id])
        self.assertEqual([n.id for n in query(color="#DCEBD5")], [new.id])
        self.assertEqual([n.id for n in query(text="zebra")], [old.id])
        self.notebook.update(old.id, is_pinned=True)
        self.assertEqual(query(sort="title")[0].id, old.id)

    def test_duplicate_is_independent(self):
        note = self.notebook.create("checklist", data={"items": [new_item("a")]}, x=10, y=10)
        copy = self.notebook.duplicate(note.id)
        self.notebook.toggle_item(copy.id, copy.data["items"][0]["id"])
        self.assertFalse(self.notebook.get(note.id).data["items"][0]["done"])
        self.assertEqual((copy.x, copy.y), (38, 38))

    def test_undo_includes_pending_text(self):
        note = self.notebook.create(body="antes")
        self.notebook.edit(note.id, body="depois")
        self.assertEqual(self.notebook.undo(note.id).body, "antes")
        self.assertEqual(self.notebook.redo(note.id).body, "depois")

    def test_templates(self):
        for template in self.notebook.templates():
            self.assertTrue(self.notebook.create_from_template(template["id"]).title)
        note = self.notebook.create("checklist", data={"items": [new_item("x", True)]}, tags=["t"])
        template = self.notebook.save_as_template(note.id, "Meu")
        created = self.notebook.create_from_template(template)
        self.assertFalse(created.data["items"][0]["done"])
        self.assertNotEqual(created.data["items"][0]["id"], note.data["items"][0]["id"])
        self.assertEqual(created.tags, ["t"])

    def test_external_text_becomes_the_right_kind(self):
        self.assertEqual(self.notebook.create_from_text("uma ideia").kind, "text")
        link = self.notebook.create_from_text("https://exemplo.org")
        self.assertEqual(link.data["links"][0]["url"], "https://exemplo.org")

    def test_links_are_normalized_and_unsafe_ones_refused(self):
        note = self.notebook.create("links", data={"links": [{"title": "", "url": "gnome.org"}]})
        self.assertEqual(note.data["links"][0]["url"], "https://gnome.org")
        with self.assertRaises(ValueError):
            self.notebook.set_data(note.id, links=[{"title": "", "url": "javascript:x"}])
        self.assertEqual(len(self.notebook.get(note.id).data["links"]), 1)

    def test_template_keeps_its_image_until_it_is_deleted(self):
        note = self.notebook.create_image(PNG)
        name = note.data["image"]
        template = self.notebook.save_as_template(note.id, "Moldura")
        self.notebook.trash([note.id])
        self.notebook.purge([note.id])
        self.assertIsNotNone(images.path_of(name))
        copy = self.notebook.create_from_template(template)
        self.assertEqual(copy.data["image"], name)
        self.notebook.storage.delete_template(template)
        self.notebook.trash([copy.id])
        self.notebook.purge([copy.id])
        self.assertIsNone(images.path_of(name))

    def test_images_keep_proportion_and_are_cleaned_with_the_note(self):
        note = self.notebook.create_image(PNG)
        self.assertEqual((note.data["width"], note.data["height"]), (4, 2))
        self.assertEqual(note.width, note.height * 2)
        path = images.path_of(note.data["image"])
        self.assertTrue(path.exists())
        self.notebook.trash([note.id])
        self.assertTrue(path.exists())
        self.notebook.empty_trash()
        self.assertFalse(path.exists())
        with self.assertRaises(images.ImageError):
            images.store_file(self.root / "nada.png")


class LinkedFileTest(NotebookTestCase):
    def setUp(self):
        super().setUp()
        self.file = self.root / "ideias.md"
        self.file.write_text("primeira\n")
        self.note = self.notebook.create_linked(self.file)

    def test_reads_and_writes_the_file(self):
        self.assertEqual((self.note.kind, self.note.body), ("markdown", "primeira\n"))
        self.file.chmod(0o640)
        self.notebook.update(self.note.id, body="segunda\n")
        self.assertEqual(self.file.read_text(), "segunda\n")
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o640)

    def test_follows_external_changes(self):
        run_loop(0.05)
        self.file.write_text("de fora")
        limit = time.monotonic() + 4
        while self.notebook.get(self.note.id).body != "de fora" and time.monotonic() < limit:
            run_loop(0.1)
        self.assertEqual(self.notebook.get(self.note.id).body, "de fora")

    def test_never_overwrites_an_unseen_external_change(self):
        broken = []
        self.notebook.connect("link-broken", lambda _n, note_id: broken.append(note_id))
        self.file.write_text("mudou fora")
        self.notebook.update(self.note.id, body="minha versão")
        self.assertEqual(self.file.read_text(), "mudou fora")
        note = self.notebook.get(self.note.id)
        self.assertEqual((note.body, note.linked_path, broken), ("minha versão", "", [note.id]))

    def test_missing_file_keeps_the_note(self):
        self.file.unlink()
        self.assertEqual(self.reopen().get(self.note.id).body, "primeira\n")

    def test_changes_made_while_closed_are_loaded(self):
        self.notebook.close()
        self.file.write_text("enquanto fechado")
        self.notebook = self.open()
        self.assertEqual(self.notebook.get(self.note.id).body, "enquanto fechado")


class NotebookReminderTest(NotebookTestCase):
    def test_overdue_while_off_is_announced_once(self):
        note = self.notebook.create("reminder", title="água")
        self.notebook.set_reminder(note.id, datetime.now() - timedelta(days=3), "daily")
        self.reopen()
        fired = []
        self.notebook.connect("reminder-fired", lambda _n, note_id, _due: fired.append(note_id))
        self.notebook.check_reminders()
        self.notebook.check_reminders()
        self.assertEqual(fired, [note.id])
        self.assertGreater(reminders.parse(self.notebook.get(note.id).reminder_at), datetime.now())

    def test_deleted_and_archived_notes_stay_silent(self):
        for state in ("is_deleted", "is_archived"):
            note = self.notebook.create(**{state: True})
            self.notebook.set_reminder(note.id, datetime.now() - timedelta(minutes=1))
        self.notebook.connect("reminder-fired", lambda *_args: self.fail("não deveria avisar"))
        self.notebook.check_reminders()

    def test_finish_and_snooze(self):
        note = self.notebook.create()
        self.notebook.set_reminder(note.id, datetime.now() - timedelta(minutes=1))
        self.assertTrue(self.notebook.snooze(note.id).reminder_due)
        finished = self.notebook.finish_reminder(note.id)
        self.assertEqual((finished.reminder_due, finished.reminder_at), ("", ""))

    def test_single_reminder_waits_for_the_user_after_firing(self):
        note = self.notebook.create()
        self.notebook.set_reminder(note.id, datetime.now() - timedelta(minutes=1))
        self.notebook.check_reminders()
        waiting = self.notebook.get(note.id)
        self.assertTrue(waiting.reminder_fired and waiting.reminder_at)
        self.assertEqual([n.id for n in self.notebook.query("reminders")], [note.id])
