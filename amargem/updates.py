"""Atualização pedida pelo usuário: consulta ao GitHub, download conferido e instalação.

É o único acesso do aplicativo à internet, e nenhuma função daqui é chamada sem um clique. As regras
são as do Entrelinhas: a versão estável tem prioridade, uma pré-release é sempre anunciada como tal
e nada é instalado sem antes conferir o pacote.
"""

import hashlib
import http.client
import json
import logging
import re
import shutil
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gi.repository import GLib

from . import __version__, paths
from .i18n import _

log = logging.getLogger(__name__)
RELEASES = "https://api.github.com/repos/Davi-Mascarenhas/a-margem/releases?per_page=30"
DOWNLOADS = "https://github.com/Davi-Mascarenhas/a-margem/releases/download/"
SCHEME = "https"
CHECK_TIMEOUT, DOWNLOAD_TIMEOUT = 25, 180
MAX_LIST, MAX_PACKAGE = 4 * 1024 * 1024, 64 * 1024 * 1024
PACKAGE = "a-margem"
INSTALLED_ROOT = Path("/usr/share/a-margem")
TOOLS = ("pkexec", "apt-get", "dpkg-deb", "dpkg-query")
# Códigos do pkexec: a janela da senha foi fechada ou a autorização não foi dada.
DISMISSED, NOT_AUTHORIZED = 126, 127

_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+\S+)?")
_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")


class UpdateError(Exception):
    """A mensagem é escrita para quem está usando o aplicativo."""


class Dismissed(UpdateError):
    pass


@dataclass(frozen=True)
class Version:
    numbers: tuple[int, int, int]
    preview: str = ""

    @classmethod
    def parse(cls, text: str) -> "Version | None":
        match = _VERSION.fullmatch(text.strip())
        if match is None:
            return None
        major, minor, patch, preview = match.groups()
        return cls((int(major), int(minor), int(patch)), preview or "")

    @property
    def order(self) -> tuple[Any, ...]:
        """Por partes, como no versionamento semântico: rc.2 < rc.10 < versão final."""
        parts = [(0, int(part), "") if part.isdigit() else (1, 0, part)
                 for part in self.preview.split(".")]
        return (self.numbers, not self.preview, parts if self.preview else [])

    @property
    def debian(self) -> str:
        """O til faz o apt ordenar a pré-release antes da versão final."""
        return str(self).replace("-", "~", 1)

    def __str__(self) -> str:
        return ".".join(map(str, self.numbers)) + (f"-{self.preview}" if self.preview else "")


@dataclass(frozen=True)
class Release:
    version: Version
    notes: str
    prerelease: bool
    url: str
    size: int
    digest: str


def _release(entry: Any) -> Release | None:
    """Uma versão publicada com o pacote e a soma dele; o que faltar a deixa de fora."""
    try:
        version = Version.parse(entry["tag_name"])
        if version is None or entry["draft"]:
            return None
        name = f"{PACKAGE}_{version}_all.deb"
        asset = next(item for item in entry["assets"] if item["name"] == name)
        digest = _DIGEST.fullmatch(asset["digest"])
        if digest is None or asset["state"] != "uploaded" or not 0 < asset["size"] <= MAX_PACKAGE:
            return None
        url = asset["browser_download_url"]
        if not url.startswith(DOWNLOADS):
            return None
        return Release(version, clean_notes(entry["body"] or ""),
                       bool(version.preview or entry["prerelease"]), url, asset["size"], digest[1])
    except (KeyError, TypeError, StopIteration):
        return None


def choose(entries: Any, current: str = __version__) -> Release | None:
    """A estável mais nova; só sem ela, a pré-release mais nova."""
    installed = Version.parse(current)
    if not isinstance(entries, list) or installed is None:
        raise UpdateError(_("O GitHub respondeu de um jeito inesperado. Tente de novo mais tarde."))
    newer = [release for release in map(_release, entries)
             if release and release.version.order > installed.order]
    stable = [release for release in newer if not release.prerelease]
    return max(stable or newer, key=lambda release: release.version.order, default=None)


def clean_notes(text: str) -> str:
    """As notas da versão sem as marcas de Markdown nem as instruções de instalação."""
    text = re.split(r"^#+\s*Instala", text.replace("\r\n", "\n"), maxsplit=1, flags=re.M)[0]
    text = re.sub(r"^```.*$|^#+\s*", "", text, flags=re.M)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^[-*]\s+", "• ", text, flags=re.M)
    text = re.sub(r"\*\*|`", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:4000]


# Rede


class _SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, url):
        if not url.startswith(f"{SCHEME}://"):
            raise UpdateError(_("O pacote precisa usar uma conexão HTTPS."))
        return super().redirect_request(request, file, code, message, headers, url)


def _open(url: str, timeout: float, accept: str) -> Any:
    if not url.startswith(f"{SCHEME}://"):
        raise UpdateError(_("O pacote precisa usar uma conexão HTTPS."))
    # O GitHub exige um nome de cliente; nada do usuário nem do computador vai junto.
    request = urllib.request.Request(url, headers={"User-Agent": PACKAGE, "Accept": accept})
    return urllib.request.build_opener(_SecureRedirect).open(request, timeout=timeout)


def _explain(error: Exception) -> str:
    reason = getattr(error, "reason", error)
    if isinstance(error, urllib.error.HTTPError):
        if error.code in (403, 429):
            return _("O GitHub limitou as consultas por enquanto. Tente de novo mais tarde.")
        return _("O GitHub respondeu de um jeito inesperado. Tente de novo mais tarde.")
    if isinstance(reason, ssl.SSLError):
        return _("Não foi possível confirmar a identidade do GitHub. Nada foi baixado.")
    if isinstance(error, ValueError):
        return _("O GitHub respondeu de um jeito inesperado. Tente de novo mais tarde.")
    return _("Sem resposta do GitHub. Confira sua conexão e tente de novo.")


def fetch() -> Release | None:
    try:
        with _open(RELEASES, CHECK_TIMEOUT, "application/vnd.github+json") as response:
            content = response.read(MAX_LIST + 1)
        if len(content) > MAX_LIST:
            raise ValueError("lista grande demais")
        return choose(json.loads(content))
    except (OSError, ValueError, http.client.HTTPException) as error:
        log.warning("Falha ao procurar atualização: %s", type(error).__name__)
        raise UpdateError(_explain(error)) from error


def _folder() -> Path:
    return paths.cache_dir() / "atualizacao"


def discard() -> None:
    shutil.rmtree(_folder(), ignore_errors=True)


def download(release: Release, progress: Callable[[int, int], None]) -> Path:
    """Baixa e confere o pacote; um arquivo que não confere nunca chega ao nome final."""
    discard()
    target = _folder() / f"{PACKAGE}_{release.version}_all.deb"
    try:
        target.parent.mkdir(mode=0o700)
        partial = target.with_suffix(".parte")
        deadline = time.monotonic() + DOWNLOAD_TIMEOUT
        with _open(release.url, CHECK_TIMEOUT, "application/octet-stream") as response, \
                partial.open("wb") as file:
            received = 0
            while chunk := response.read(64 * 1024):
                received += len(chunk)
                if received > release.size:
                    break  # A conferência abaixo recusa o arquivo.
                if time.monotonic() > deadline:
                    raise TimeoutError
                file.write(chunk)
                progress(received, release.size)
        verify(partial, release)
        partial.rename(target)
        return target
    except UpdateError:
        discard()
        raise
    except (OSError, ValueError, http.client.HTTPException) as error:
        discard()
        log.warning("Falha ao baixar atualização: %s", type(error).__name__)
        network = isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError,
                                     ssl.SSLError, http.client.HTTPException))
        raise UpdateError(_explain(error) if network else
                          _("Não foi possível guardar o pacote neste computador.")) from error


def verify(path: Path, release: Release) -> None:
    """Confere os bytes com o que foi publicado e o conteúdo com o que foi anunciado."""
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if path.stat().st_size != release.size or digest != release.digest:
        raise UpdateError(_("O pacote baixado não confere com o publicado e foi descartado."))
    result = subprocess.run(
        ["dpkg-deb", "--showformat=${Package} ${Version}", "--show", str(path)],
        capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if result.returncode or result.stdout.strip() != f"{PACKAGE} {release.version.debian}":
        raise UpdateError(_("O arquivo publicado não é o pacote desta versão e foi descartado."))


# Instalação


def can_install() -> bool:
    """Só o pacote .deb se atualiza por aqui; outras cópias seguem o próprio caminho."""
    return Path(__file__).is_relative_to(INSTALLED_ROOT) and all(map(shutil.which, TOOLS))


def install(path: Path, release: Release) -> None:
    """Pede a senha pelo sistema e entrega o pacote ao apt."""
    try:
        verify(path, release)  # O arquivo pode ter mudado desde o download.
    except OSError as error:
        raise UpdateError(
            _("O pacote baixado não está mais disponível. Procure de novo.")) from error
    result = subprocess.run(
        [shutil.which("pkexec") or "pkexec", shutil.which("apt-get") or "apt-get", "install",
         "--yes", "-o", "DPkg::Lock::Timeout=60", str(path)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode == DISMISSED:
        raise Dismissed(_("Instalação cancelada. O pacote conferido continua pronto."))
    if result.returncode == NOT_AUTHORIZED:
        raise UpdateError(_("O sistema não autorizou a instalação."))
    if result.returncode or installed_version() != release.version.debian:
        log.warning("A instalação terminou com o código %s", result.returncode)
        raise UpdateError(_("O sistema não concluiu a instalação. Outro programa pode estar "
                            "instalando pacotes; tente de novo em instantes."))


def installed_version() -> str:
    result = subprocess.run(["dpkg-query", "-W", "-f", "${Version}", PACKAGE],
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return result.stdout.strip() if result.returncode == 0 else ""


class Updater:
    """Uma operação por vez. Vive no aplicativo: fechar as configurações não a interrompe.

    `phase`: idle, checking, current, waiting, available, downloading, ready, installing,
    installed ou error.
    """

    def __init__(self, prepare: Callable[[], bool], finished: Callable[[Release], None]):
        self.phase, self.message = "idle", ""
        self.release: Release | None = None
        self.progress = 0.0
        self._package: Path | None = None
        self._prepare, self._finished = prepare, finished
        self._listeners: list[Callable[[], None]] = []

    @property
    def busy(self) -> bool:
        return self.phase in ("checking", "downloading", "installing")

    def connect(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def check(self) -> None:
        """Chame só depois de o usuário permitir esta consulta."""
        if self.busy:
            return
        self.release, self._package = None, None
        self._run("checking", fetch, self._checked)

    def _checked(self, release: Release | None) -> None:
        self.release = release
        self._show("available" if release else "current")

    def wait_for_stable(self) -> None:
        """Descarta a oferta e não agenda nada."""
        if self.busy or not (self.release and self.release.prerelease):
            return
        self.release, self._package = None, None
        discard()
        self._show("waiting")

    def apply(self) -> None:
        """Baixa, se ainda for preciso, e instala."""
        release = self.release
        if self.busy or release is None or not can_install():
            return
        if self._package:
            self._install(self._package)
            return
        self.progress = 0.0

        def progress(received: int, total: int) -> None:
            GLib.idle_add(self._progressed, received / total)

        self._run("downloading", lambda: download(release, progress), self._install)

    def _progressed(self, progress: float) -> bool:
        if self.phase == "downloading":
            self.progress = progress
            self._notify()
        return GLib.SOURCE_REMOVE

    def _install(self, package: Path) -> None:
        self._package = package
        if not self._prepare():
            self._show("ready", _("Há texto que ainda não foi salvo. Nada foi instalado."))
            return
        release = self.release
        self._run("installing", lambda: install(package, release), self._installed)

    def _installed(self, _result: None) -> None:
        discard()
        self._package = None
        self._show("installed")
        self._finished(self.release)

    def _run(self, phase: str, work: Callable[[], Any], done: Callable[[Any], None]) -> None:
        self._show(phase)

        def finish(result: Any, error: UpdateError | None) -> bool:
            if error is None:
                done(result)
            elif isinstance(error, Dismissed):
                self._show("ready", str(error))
            else:
                if self._package and not self._package.is_file():
                    self._package = None
                self._show("error", str(error))
            return GLib.SOURCE_REMOVE

        def run() -> None:
            try:
                result, error = work(), None
            except UpdateError as failure:
                result, error = None, failure
            except Exception as failure:
                log.warning("Falha na atualização: %s", type(failure).__name__)
                result, error = None, UpdateError(_("Não foi possível concluir a atualização."))
            GLib.idle_add(finish, result, error)

        threading.Thread(target=run, name="atualizacao", daemon=True).start()

    def _show(self, phase: str, message: str = "") -> None:
        self.phase, self.message = phase, message
        self._notify()

    def _notify(self) -> None:
        for listener in tuple(self._listeners):
            listener()
