"""Interface montada sem ser apresentada. Exige um monitor, mas não abre janelas."""

import os
import unittest
from datetime import datetime, timedelta
from unittest import mock

from base import PNG, ProfileTestCase

# Nada aqui deve alcançar o barramento da sessão nem uma instância em uso.
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from amargem import images
from amargem.config import Config
from amargem.models import KINDS, STYLES
from amargem.notebook import Notebook
from amargem.shell import ExtensionManager
from amargem.storage import Storage

HAS_DISPLAY = Gtk.init_check()


class FakeApplication(Adw.Application):
    def __init__(self, notebook):
        super().__init__(flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.notebook = notebook
        self.config = notebook.config
        self.extension = ExtensionManager(None)
        self.shell_active = False
        self.opened = []
        self.open_note = self.present_note = self.opened.append
        self.new_note = lambda kind=None: notebook.create(kind)
        self.open_preferences = lambda page="": None
        self.watch_shell = lambda listener: lambda: None


def descendants(widget, kind):
    child = widget.get_first_child()
    while child:
        if isinstance(child, kind):
            yield child
        yield from descendants(child, kind)
        child = child.get_next_sibling()


@unittest.skipUnless(HAS_DISPLAY, "sem monitor disponível")
class InterfaceTestCase(ProfileTestCase):
    def setUp(self):
        super().setUp()
        config = Config()
        config["onboarding_done"] = True
        self.notebook = Notebook(Storage(), config)
        self.app = FakeApplication(self.notebook)
        self.app.register(None)
        self.addCleanup(self.notebook.close)

    def window(self, note):
        from amargem.ui.note_window import NoteWindow

        window = NoteWindow(self.app, note.id)
        self.addCleanup(window.destroy)
        return window


class NoteWindowTest(InterfaceTestCase):
    def test_every_kind_and_style_can_be_built(self):
        for kind in KINDS:
            for style in STYLES:
                with self.subTest(kind=kind, style=style):
                    window = self.window(self.notebook.create(kind, style=style))
                    self.assertTrue(window.has_css_class(style))
                    window.focus_content()

    def test_typing_is_saved(self):
        note = self.notebook.create("text")
        window = self.window(note)
        window.editor.buffer.set_text("pão & café")
        window._title.set_text("Título")
        self.notebook.flush()
        saved = self.notebook.get(note.id)
        self.assertEqual((saved.body, saved.title), ("pão & café", "Título"))

    def test_outside_changes_reach_the_editor(self):
        note = self.notebook.create("text", body="antes")
        window = self.window(note)
        self.notebook.update(note.id, body="depois", style="terminal")
        self.assertEqual(window.editor.text, "depois")
        self.assertTrue(window.has_css_class("terminal"))
        self.assertFalse(window.has_css_class("paper"))

    def test_checklist_rows_follow_items(self):
        note = self.notebook.create("checklist", data={"items": [{"text": "um"}, {"text": "dois"}]})
        editor = self.window(note).editor
        first, second = (item["id"] for item in self.notebook.get(note.id).data["items"])
        editor.toggle(first)
        editor.move(second, -1)
        items = self.notebook.get(note.id).data["items"]
        self.assertEqual([(item["text"], item["done"]) for item in items],
                         [("dois", False), ("um", True)])
        editor.insert_after(second)
        self.assertEqual(len(self.notebook.get(note.id).data["items"]), 3)
        editor.remove_item(first)
        self.assertEqual(set(editor._rows), {i["id"] for i in self.notebook.get(note.id).data["items"]})

    def test_moving_items_down_lands_on_the_target(self):
        note = self.notebook.create("checklist", data={"items": [{"text": t} for t in "abc"]})
        editor = self.window(note).editor
        ids = [item["id"] for item in self.notebook.get(note.id).data["items"]]
        self.assertTrue(editor.move_before(ids[0], ids[2]))
        self.assertEqual("".join(i["text"] for i in self.notebook.get(note.id).data["items"]), "bca")
        self.assertFalse(editor.move_before("inexistente", ids[0]))

    def test_unsafe_link_is_refused(self):
        note = self.notebook.create("links")
        editor = self.window(note).editor
        editor._show_form()
        editor._url.set_text("javascript:alert(1)")
        editor._confirm(None)
        self.assertEqual(self.notebook.get(note.id).data.get("links", []), [])
        editor._url.set_text("gnome.org")
        editor._confirm(None)
        self.assertEqual(self.notebook.get(note.id).data["links"][0]["url"], "https://gnome.org")

    def test_menu_mentions_entrelinhas_only_when_installed(self):
        from amargem.ui import note_window

        window = self.window(self.notebook.create("text"))

        def labels(model):
            for index in range(model.get_n_items()):
                value = model.get_item_attribute_value(index, "label")
                if value:
                    yield value.get_string()
                section = model.get_item_link(index, "section")
                if section:
                    yield from labels(section)

        with mock.patch.object(note_window.entrelinhas, "detect", return_value=None):
            self.assertNotIn("Continuar no Entrelinhas", list(labels(window._menu_model())))
        with mock.patch.object(note_window.entrelinhas, "detect", return_value=object()):
            self.assertIn("Continuar no Entrelinhas", list(labels(window._menu_model())))


class CentralTest(InterfaceTestCase):
    def central(self):
        from amargem.ui.main_window import MainWindow

        window = MainWindow(self.app)
        self.addCleanup(window.destroy)
        self.addCleanup(window.emit, "close-request")
        return window

    def shown(self, window):
        return [item.note.title for item in window._store]

    def test_search_filters_and_empty_state(self):
        self.notebook.create("text", title="Café", color="#DCEBD5")
        self.notebook.create("checklist", title="Feira")
        window = self.central()
        self.assertCountEqual(self.shown(window), ["Café", "Feira"])
        window.search.set_text("cafe")
        window.refresh()
        self.assertEqual(self.shown(window), ["Café"])
        window.search.set_text("nada disso")
        window.refresh()
        self.assertEqual(window._stack.get_visible_child_name(), "empty")
        window._clear_filters()
        window._filter_color("#DCEBD5")
        self.assertEqual(self.shown(window), ["Café"])

    def test_batch_trash_and_undo(self):
        for title in "abc":
            self.notebook.create("text", title=title)
        window = self.central()
        for item in list(window._store)[:2]:
            window.toggle_selection(item)
        ids = window._selected_ids()
        window.activate_action("win.note-trash", GLib.Variant("as", ids))
        window.refresh()
        self.assertEqual(len(self.shown(window)), 1)
        self.assertFalse(window.selecting)
        window.activate_action("win.undo")
        window.refresh()
        self.assertEqual(len(self.shown(window)), 3)

    def test_tags_appear_and_leave_the_sidebar(self):
        note = self.notebook.create("text", tags=["casa"])
        window = self.central()
        window._tags.select_row(window._tags.get_row_at_index(0))
        self.assertEqual(window._tag, "casa")
        self.notebook.update(note.id, tags=[])
        window.refresh()
        self.assertEqual((window._section, window._tag), ("all", ""))

    def test_archived_note_is_not_opened(self):
        note = self.notebook.create("text", is_archived=True)
        window = self.central()
        window._open(self.notebook.get(note.id))
        self.assertEqual(self.app.opened, [])

    def test_every_preview_can_be_drawn(self):
        from amargem.ui.cards import NoteCard, NoteItem, NoteRow

        window = self.central()
        picture = images.store(PNG)
        target = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        extra = {"image": picture, "countdown": {"target": target},
                 "checklist": {"items": [{"text": "<b>&", "done": True}]}}
        for kind in KINDS:
            for body in ("", "<i>&amp; **a** `b`"):
                note = self.notebook.create(kind, body=body, data=extra.get(kind, {}))
                for view in (NoteCard, NoteRow):
                    with self.subTest(kind=kind, view=view.__name__):
                        widget = view(window)
                        widget.bind(NoteItem(note))
                        widget.unbind()

    def test_preferences_write_the_configuration(self):
        from amargem.ui.preferences import PreferencesDialog

        dialog = PreferencesDialog(self.central())
        rows = {row.get_title(): row for row in descendants(dialog._appearance(), Adw.PreferencesRow)}
        rows["Animações"].set_active(False)
        rows["Tema"].set_selected(2)
        self.assertFalse(self.notebook.config["animations"])
        self.assertEqual(self.notebook.config["theme"], "dark")
        dialog.force_close()

    def test_onboarding_is_remembered(self):
        from amargem.ui.onboarding import OnboardingDialog

        self.notebook.config["onboarding_done"] = False
        dialog = OnboardingDialog(self.central())
        self.assertEqual(len(dialog._pages), 5)
        dialog.emit("closed")
        self.assertTrue(self.notebook.config["onboarding_done"])


if __name__ == "__main__":
    unittest.main()
