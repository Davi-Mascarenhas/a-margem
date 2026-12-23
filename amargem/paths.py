"""Diretórios XDG, sempre lidos do ambiente no momento do uso."""

import os
from pathlib import Path

DIRECTORY = "a-margem"


def _base(variable: str, fallback: str) -> Path:
    value = os.environ.get(variable, "")
    # A especificação XDG manda ignorar caminhos relativos.
    if value and os.path.isabs(value):
        return Path(value)
    return Path(os.path.expanduser("~")) / fallback


def data_home() -> Path:
    return _base("XDG_DATA_HOME", ".local/share")


def config_home() -> Path:
    return _base("XDG_CONFIG_HOME", ".config")


def cache_home() -> Path:
    return _base("XDG_CACHE_HOME", ".cache")


def data_dirs() -> list[Path]:
    """Diretórios de dados do usuário e do sistema, em ordem de prioridade."""
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [data_home(), *(Path(item) for item in system.split(":") if os.path.isabs(item))]


def data_dir() -> Path:
    return _private(data_home() / DIRECTORY)


def config_dir() -> Path:
    return _private(config_home() / DIRECTORY)


def cache_dir() -> Path:
    return _private(cache_home() / DIRECTORY)


def database_path() -> Path:
    return data_dir() / "notas.sqlite3"


def images_dir() -> Path:
    return _private(data_dir() / "imagens")


def documents_dir() -> Path:
    return _private(data_dir() / "documentos")


def config_path() -> Path:
    return config_dir() / "config.json"


def sync_path() -> Path:
    """Arquivo em comum com o Entrelinhas. A pasta só é criada quando houver o que observar."""
    return config_home() / "entrelinhas-amargem" / "sync.json"


def autostart_path() -> Path:
    return config_home() / "autostart" / "io.github.bitdevy.amargem.desktop"


def _private(path: Path) -> Path:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def icon_dirs() -> list[Path]:
    """Ícones próprios da interface e, ao executar do repositório, o do aplicativo."""
    package = Path(__file__).resolve().parent
    return [path for path in (package / "icons", package.parent / "data" / "icons") if path.is_dir()]
