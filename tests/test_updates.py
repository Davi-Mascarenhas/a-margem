"""Atualização contra um servidor local: nenhum teste alcança a internet."""

import hashlib
import http.server
import json
import shutil
import subprocess
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from gi.repository import GLib

from amargem import updates
from amargem.updates import Dismissed, UpdateError, Updater, Version, choose, clean_notes
from base import ProfileTestCase


class Server(http.server.ThreadingHTTPServer):
    """Responde com o que estiver em `pages`: (código, conteúdo ou destino)."""

    def __init__(self):
        self.pages, self.requests = {}, []
        super().__init__(("127.0.0.1", 0), Handler)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append((self.path, dict(self.headers)))
        code, content = self.server.pages.get(self.path, (404, b""))
        self.send_response(code)
        if code == 302:
            self.send_header("Location", content)
            content = b""
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_args):
        pass


class UpdateTestCase(ProfileTestCase):
    def setUp(self):
        super().setUp()
        self.server = Server()
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        for name, value in (("SCHEME", "http"), ("RELEASES", f"{self.address}/lista"),
                            ("DOWNLOADS", f"{self.address}/baixar/"), ("__version__", "1.0.0")):
            patcher = mock.patch.object(updates, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tools = self.root / "bin"
        self.tools.mkdir()

    def package(self, version, name="a-margem"):
        """Um .deb de verdade, com só os metadados."""
        stage = self.root / f"pacote-{name}-{version}"
        (stage / "DEBIAN").mkdir(parents=True)
        (stage / "DEBIAN/control").write_text(
            f"Package: {name}\nVersion: {version}\nArchitecture: all\n"
            "Maintainer: Teste <teste@example.org>\nDescription: teste\n")
        target = stage.with_suffix(".deb")
        subprocess.run(["dpkg-deb", "--build", str(stage), str(target)],
                       check=True, capture_output=True)
        return target.read_bytes()

    def entry(self, version, content=b"pacote", **changes):
        """Uma versão publicada, como o GitHub a descreve, já com o pacote no servidor."""
        name = f"a-margem_{version}_all.deb"
        path = f"/baixar/v{version}/{name}"
        self.server.pages[path] = (200, content)
        return {
            "tag_name": f"v{version}", "draft": False, "prerelease": "-" in version,
            "body": f"Notas da {version}", "assets": [{
                "name": name, "state": "uploaded", "size": len(content),
                "digest": f"sha256:{hashlib.sha256(content).hexdigest()}",
                "browser_download_url": self.address + path,
            }], **changes,
        }

    def publish(self, *entries):
        self.server.pages["/lista"] = (200, json.dumps(entries).encode())

    def tool(self, name, script):
        path = self.tools / name
        path.write_text(f"#!/bin/sh\n{script}\n")
        path.chmod(0o755)


class ChoiceTest(UpdateTestCase):
    def version(self, *entries, current="1.0.0"):
        release = choose(list(entries), current)
        return release and str(release.version)

    def test_versions_are_compared_by_parts(self):
        ordered = ["0.2.9", "0.2.10", "0.10.0-beta", "0.10.0-rc.2", "0.10.0-rc.10", "0.10.0", "1.0.0"]
        versions = [Version.parse(text) for text in ordered]
        self.assertEqual(sorted(versions[::-1], key=lambda item: item.order), versions)
        self.assertEqual([str(version) for version in versions], ordered)
        self.assertEqual(Version.parse("v1.2.3+abc"), Version.parse("1.2.3"))
        for invalid in ("", "1.2", "1.2.3.4", "1.2.3-", "nova"):
            self.assertIsNone(Version.parse(invalid))

    def test_stable_has_priority_and_nothing_goes_back(self):
        old, same, stable, preview = map(
            self.entry, ("0.9.0", "1.0.0", "1.1.0", "1.2.0-rc.1"))
        self.assertIsNone(self.version(old, same))
        self.assertEqual(self.version(preview, same, stable, old), "1.1.0")
        self.assertEqual(self.version(preview, same, old), "1.2.0-rc.1")
        self.assertIsNone(self.version(self.entry("1.0.0-rc.9")))
        self.assertEqual(self.version(self.entry("1.0.0"), current="1.0.0-rc.9"), "1.0.0")

    def test_previews_are_announced_even_when_only_the_mark_says_so(self):
        for entry in (self.entry("2.0.0", prerelease=True),
                      self.entry("2.0.0-rc.1", prerelease=False)):
            self.assertTrue(choose([entry], "1.0.0").prerelease)
        self.assertFalse(choose([self.entry("2.0.0")], "1.0.0").prerelease)

    def test_incomplete_releases_are_not_offered(self):
        entries = [self.entry("2.0.0", draft=True), self.entry("2.0.0", assets=[]),
                   self.entry("2.0.0", tag_name="nova"), {}, None, "texto"]
        for name, value in (("digest", None), ("digest", "md5:1"), ("state", "starter"),
                            ("size", 0), ("size", updates.MAX_PACKAGE + 1),
                            ("browser_download_url", "https://example.org/a-margem.deb")):
            entry = self.entry("2.0.0")
            entry["assets"][0][name] = value
            entries.append(entry)
        self.assertIsNone(self.version(*entries))

    def test_notes_become_plain_text(self):
        notes = "Resumo.\r\n\r\n### Mural\r\n\r\n- **Botão** `novo`, veja [aqui](https://x.org)\r\n" \
                "\r\n### Instalação\r\n\r\n```sh\r\nsudo apt install\r\n```\r\n"
        self.assertEqual(clean_notes(notes), "Resumo.\n\nMural\n\n• Botão novo, veja aqui")


@unittest.skipUnless(shutil.which("dpkg-deb"), "requer dpkg-deb")
class DownloadTest(UpdateTestCase):
    def test_check_sends_nothing_about_the_user(self):
        self.publish(self.entry("1.1.0"))
        self.assertEqual(str(updates.fetch().version), "1.1.0")
        (path, headers), = self.server.requests
        self.assertEqual((path, headers["User-Agent"]), ("/lista", "a-margem"))
        self.assertLessEqual(
            headers.keys(), {"User-Agent", "Accept", "Accept-Encoding", "Host", "Connection"})

    def test_problems_are_explained(self):
        for page, expected in (((403, b""), "limitou"), ((429, b""), "limitou"),
                               ((500, b""), "inesperado"), ((404, b""), "inesperado"),
                               ((200, b"<html>"), "inesperado"), ((200, b"{}"), "inesperado"),
                               ((302, "ftp://example.org/"), "HTTPS")):
            with self.subTest(page=page):
                self.server.pages["/lista"] = page
                with self.assertRaisesRegex(UpdateError, expected):
                    updates.fetch()
        with mock.patch.object(updates, "RELEASES", "http://127.0.0.1:1/"), \
                self.assertRaisesRegex(UpdateError, "conexão"):
            updates.fetch()
        with mock.patch.object(updates, "SCHEME", "https"), \
                self.assertRaisesRegex(UpdateError, "HTTPS"):
            updates.fetch()

    def test_verified_package_is_kept_until_discarded(self):
        content, progress = self.package("1.1.0~rc.2"), []
        release = choose([self.entry("1.1.0-rc.2", content)])
        path = updates.download(release, lambda *values: progress.append(values))
        self.assertEqual(path.read_bytes(), content)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(progress[-1], (len(content), len(content)))
        updates.discard()
        self.assertFalse(path.parent.exists())

    def test_wrong_packages_are_refused_and_erased(self):
        good = self.package("1.1.0")
        cases = {
            "adulterado": good[:-1] + b"x", "incompleto": good[:-9], "maior": good + b"x" * 90,
        }
        for name, served in cases.items():
            with self.subTest(name):
                release = choose([self.entry("1.1.0", good)])
                self.server.pages[release.url.removeprefix(self.address)] = (200, served)
                with self.assertRaisesRegex(UpdateError, "não confere"):
                    updates.download(release, lambda *_values: None)
                self.assertFalse(updates._folder().exists())
        for content in (self.package("1.0.9"), self.package("1.1.0", "outro"), b"nem pacote"):
            with self.assertRaisesRegex(UpdateError, "não é o pacote"):
                updates.download(choose([self.entry("1.1.0", content)]), lambda *_values: None)
            self.assertFalse(updates._folder().exists())


@unittest.skipUnless(shutil.which("dpkg-deb"), "requer dpkg-deb")
class UpdaterTest(UpdateTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(updates, "can_install", return_value=True)
        self.can_install = patcher.start()
        self.addCleanup(patcher.stop)
        self.log = self.root / "pkexec.log"
        self.saved, self.finished = True, []
        self.updater = Updater(lambda: self.saved, self.finished.append)
        self.phases = []
        self.updater.connect(lambda: self.phases.append(self.updater.phase))
        self.installs(0)

    def installs(self, code, version="1.1.0"):
        """O pkexec do teste só anota o pedido: nada é instalado de verdade."""
        self.tool("pkexec", f'echo "$@" >> "{self.log}"\nexit {code}')
        self.tool("dpkg-query", f'printf %s "{version}"')

    def wait(self):
        deadline = time.monotonic() + 10
        while self.updater.busy and time.monotonic() < deadline:
            GLib.MainContext.default().iteration(True)
        self.assertFalse(self.updater.busy)

    def offer(self, version="1.1.0"):
        self.publish(self.entry(version, self.package(Version.parse(version).debian)))
        self.updater.check()
        self.updater.check()  # Um segundo clique não começa outra consulta.
        self.wait()
        self.assertEqual(len(self.server.requests), 1)

    def test_nothing_happens_until_asked(self):
        self.updater.apply()
        self.updater.wait_for_stable()
        self.assertEqual((self.updater.phase, self.server.requests), ("idle", []))

    def test_whole_path_installs_the_verified_package(self):
        self.offer()
        self.assertEqual(self.updater.phase, "available")
        self.updater.apply()
        self.wait()
        self.assertEqual(self.updater.phase, "installed")
        self.assertEqual([str(release.version) for release in self.finished], ["1.1.0"])
        command = self.log.read_text().split()
        self.assertEqual(command[:3], [shutil.which("apt-get"), "install", "--yes"])
        self.assertTrue(command[-1].endswith("/a-margem_1.1.0_all.deb"))
        self.assertEqual(list(dict.fromkeys(self.phases)),
                         ["checking", "available", "downloading", "installing", "installed"])
        self.assertFalse(updates._folder().exists())

    def test_cancelled_password_keeps_the_package(self):
        self.installs(updates.DISMISSED)
        self.offer()
        self.updater.apply()
        self.wait()
        self.assertEqual((self.updater.phase, self.finished), ("ready", []))
        self.assertIn("cancelada", self.updater.message)
        self.installs(0)
        self.updater.apply()
        self.wait()
        self.assertEqual((self.updater.phase, len(self.server.requests)), ("installed", 2))

    def test_failed_installation_is_not_a_success(self):
        for code, version, expected in ((updates.NOT_AUTHORIZED, "1.0.0", "autorizou"),
                                        (100, "1.0.0", "não concluiu"), (0, "1.0.0", "não concluiu")):
            self.installs(code, version)
            self.server.requests.clear()
            self.updater = Updater(lambda: True, self.finished.append)
            shutil.rmtree(self.root / "pacote-a-margem-1.1.0", ignore_errors=True)
            self.offer()
            self.updater.apply()
            self.wait()
            self.assertEqual((self.updater.phase, self.finished), ("error", []))
            self.assertIn(expected, self.updater.message)

    def test_package_changed_after_the_download_is_not_installed(self):
        self.installs(updates.DISMISSED)
        self.offer()
        self.updater.apply()
        self.wait()
        self.updater._package.write_bytes(b"outro conteudo")
        self.log.unlink()
        self.updater.apply()
        self.wait()
        self.assertEqual((self.updater.phase, self.log.exists()), ("error", False))

    def test_unsaved_text_blocks_the_installation(self):
        self.saved = False
        self.offer()
        self.updater.apply()
        self.wait()
        self.assertEqual((self.updater.phase, self.log.exists()), ("ready", False))
        self.assertIn("não foi salvo", self.updater.message)

    def test_waiting_for_stable_discards_the_offer(self):
        self.offer("1.1.0-rc.1")
        self.assertTrue(self.updater.release.prerelease)
        self.updater.wait_for_stable()
        self.assertEqual((self.updater.phase, self.updater.release), ("waiting", None))
        self.updater.apply()
        self.assertEqual(len(self.server.requests), 1)

    def test_copies_outside_the_package_only_learn_about_the_version(self):
        self.can_install.return_value = False
        self.offer()
        self.updater.apply()
        self.assertEqual((self.updater.phase, len(self.server.requests)), ("available", 1))

    def test_check_without_answer_can_be_repeated(self):
        self.server.pages["/lista"] = (500, b"")
        self.updater.check()
        self.wait()
        self.assertEqual(self.updater.phase, "error")
        self.publish()
        self.updater.check()
        self.wait()
        self.assertEqual((self.updater.phase, self.updater.message), ("current", ""))


class CopyTest(unittest.TestCase):
    def test_the_repository_is_not_the_package(self):
        self.assertFalse(Path(updates.__file__).is_relative_to(updates.INSTALLED_ROOT))
        self.assertFalse(updates.can_install())


if __name__ == "__main__":
    unittest.main()
