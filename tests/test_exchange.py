import json
import zipfile

from amargem import exchange, images, paths
from amargem.models import KINDS, new_item

from base import PNG
from test_notebook import NotebookTestCase


class ExchangeTest(NotebookTestCase):
    def test_exports_every_kind_in_every_format(self):
        notes = [self.notebook.create(kind, title=f"Nota/{kind}") for kind in KINDS]
        for format_name in exchange.EXPORT_FORMATS:
            path = self.root / f"tudo.{format_name}"
            exchange.export_file(notes, path)
            self.assertIn("checklist", path.read_text())
        folder = self.root / "pasta"
        folder.mkdir()
        for _round in range(2):
            exchange.export_folder(notes[:1], folder, "md")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["Nota text (2).md", "Nota text.md"])

    def test_json_round_trip(self):
        note = self.notebook.create(
            "checklist", title="Ida", data={"items": [new_item("a", True)]}, tags=["volta"],
            color="#E7DFF5", style="terminal",
        )
        path = self.root / "notas.json"
        exchange.export_file([note], path)
        copy = exchange.import_file(self.notebook, path)[0]
        self.assertNotEqual(copy.id, note.id)
        for name in ("title", "data", "tags", "color", "style", "kind"):
            self.assertEqual(getattr(copy, name), getattr(note, name))

    def test_imports_text_and_markdown(self):
        for name, kind in (("a.txt", "text"), ("b.md", "markdown")):
            path = self.root / name
            path.write_text("olá\n")
            note = exchange.import_file(self.notebook, path)[0]
            self.assertEqual((note.kind, note.title, note.body), (kind, name[0], "olá\n"))
            self.assertEqual(note.linked_path, "")

    def test_invalid_import_changes_nothing(self):
        path = self.root / "ruim.json"
        for content in ("{", "[]", '{"notes": [{"title": "boa"}, {"color": "x"}]}', '{"a": 1}'):
            path.write_text(content)
            with self.assertRaises(exchange.ExchangeError):
                exchange.import_file(self.notebook, path)
        self.assertEqual(self.notebook.storage.all(), [])


class BackupTest(NotebookTestCase):
    def setUp(self):
        super().setUp()
        self.notebook.config["theme"] = "dark"
        self.image = self.notebook.create_image(PNG, title="foto")
        self.deleted = self.notebook.create(title="na lixeira", is_deleted=True)
        self.archive = self.root / "copia.zip"
        self.notebook.edit(self.image.id, body="legenda pendente")
        exchange.create_backup(self.notebook, self.archive)

    def test_round_trip_with_images_trash_and_settings(self):
        self.notebook.trash([self.image.id])
        self.notebook.empty_trash()
        self.notebook.config["theme"] = "light"
        extra = self.notebook.create(title="posterior")
        resets = []
        self.notebook.connect("reset", resets.append)
        safety = exchange.restore_backup(self.notebook, self.archive)
        note = self.notebook.get(self.image.id)
        self.assertEqual(note.body, "legenda pendente")
        self.assertEqual(images.path_of(note.data["image"]).read_bytes(), PNG)
        self.assertTrue(self.notebook.get(self.deleted.id).is_deleted)
        self.assertEqual(self.notebook.config["theme"], "dark")
        self.assertEqual(len(resets), 1)
        self.assertIsNone(self.notebook.find(extra.id))
        # A cópia de segurança traz de volta o que existia antes da restauração.
        exchange.restore_backup(self.notebook, safety)
        self.assertEqual(self.notebook.get(extra.id).title, "posterior")
        self.assertEqual(self.reopen().get(extra.id).title, "posterior")

    def test_rejects_other_files_without_touching_the_notes(self):
        bad = self.root / "ruim.zip"
        bad.write_bytes(b"nada")
        with self.assertRaises(exchange.ExchangeError):
            exchange.restore_backup(self.notebook, bad)
        for manifest, database in (({"app": "outro"}, b""), ({"app": "a-margem", "schema": 999}, b""),
                                   ({"app": "a-margem", "schema": 1}, b"lixo" * 500)):
            with zipfile.ZipFile(bad, "w") as archive:
                archive.writestr("manifesto.json", json.dumps(manifest))
                archive.writestr("notas.sqlite3", database)
            with self.assertRaises(exchange.ExchangeError):
                exchange.restore_backup(self.notebook, bad)
        self.assertEqual(self.notebook.get(self.image.id).title, "foto")

    def test_backup_includes_images_used_only_by_templates(self):
        name = self.image.data["image"]
        self.notebook.save_as_template(self.image.id, "Moldura")
        self.notebook.trash([self.image.id])
        self.notebook.purge([self.image.id])
        destination = self.root / "modelos.zip"
        exchange.create_backup(self.notebook, destination)
        with zipfile.ZipFile(destination) as archive:
            self.assertIn(f"imagens/{name}", archive.namelist())

    def test_ignores_paths_outside_the_images_folder(self):
        with zipfile.ZipFile(self.archive, "a") as archive:
            archive.writestr("imagens/../../fora.png", b"x")
            archive.writestr("/tmp/fora.png", b"x")
        exchange.restore_backup(self.notebook, self.archive)
        self.assertEqual(list(self.root.rglob("fora.png")), [])
        self.assertEqual(len(list(paths.images_dir().iterdir())), 1)
