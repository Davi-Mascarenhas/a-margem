"""Modelos das notas, independentes de interface e de armazenamento."""

import copy
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from typing import Any

from .i18n import _

KINDS = ("text", "checklist", "reminder", "image", "links", "code", "countdown", "markdown")
STYLES = ("atmosphere", "paper", "glass", "free", "terminal")
DISPLAY_MODES = ("desktop", "floating", "above")
ALIGNMENTS = ("left", "center", "right")
FONTS = ("sans", "serif", "mono")
REPEATS = ("none", "daily", "weekly", "monthly")

KIND_LABELS = {
    "text": _("Texto"),
    "checklist": _("Lista de tarefas"),
    "reminder": _("Lembrete"),
    "image": _("Imagem"),
    "links": _("Links"),
    "code": _("Código"),
    "countdown": _("Contagem regressiva"),
    "markdown": _("Markdown"),
}
STYLE_LABELS = {
    "atmosphere": _("Atmosfera"),
    "paper": _("Papel"),
    "glass": _("Vidro"),
    "free": _("Livre"),
    "terminal": _("Terminal"),
}
MODE_LABELS = {
    "desktop": _("Área de trabalho"),
    "floating": _("Flutuante"),
    "above": _("Sempre visível"),
}
REPEAT_LABELS = {
    "none": _("Não repetir"),
    "daily": _("Todos os dias"),
    "weekly": _("Toda semana"),
    "monthly": _("Todo mês"),
}

# Quase quadradas, como um bloco adesivo. Valem só para notas novas.
DEFAULT_SIZES = {
    "text": (260, 260),
    "checklist": (270, 280),
    "reminder": (260, 260),
    "image": (280, 280),
    "links": (270, 270),
    "code": (340, 320),
    "countdown": (240, 220),
    "markdown": (300, 300),
}
MIN_WIDTH, MIN_HEIGHT = 160, 90
MAX_WIDTH, MAX_HEIGHT = 1600, 1600
MIN_FONT, MAX_FONT = 9, 40
MIN_OPACITY = 0.3
# Textos enviados por outros programas. O Entrelinhas confere o mesmo limite antes de enviar.
RECEIVE_LIMIT = 1200

# Campos que compõem o histórico de alterações.
REVISION_FIELDS = (
    "title", "body", "data", "color", "style", "opacity", "font_family", "font_size", "align",
)


class TextTooLongError(ValueError):
    def __init__(self, count: int):
        self.count = count
        super().__init__(
            _("O texto tem {count} caracteres e uma nota recebe até {limit}. Envie um trecho "
              "menor.").format(count=f"{count:_}".replace("_", "."),
                               limit=f"{RECEIVE_LIMIT:_}".replace("_", "."))
        )


def clean_received(text: str) -> str:
    """Prepara e confere um texto vindo de fora, sem nunca cortá-lo.

    A contagem é a de `docs/integracao-entrelinhas.md`: sem NUL, com quebras de linha em LF, sem
    linhas vazias nas pontas, e então um por ponto de código Unicode.
    """
    text = text.replace("\0", "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not text.strip():
        raise ValueError(_("Nenhum texto recebido."))
    if len(text) > RECEIVE_LIMIT:
        raise TextTooLongError(len(text))
    return text


def painted(note: "Note", color: str) -> dict[str, Any]:
    """Mudanças para dar uma cor à nota; na atmosfera ela não apareceria, então vira Papel."""
    return {"color": color, **({"style": "paper"} if note.style == "atmosphere" else {})}


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> float:
    return datetime.now().timestamp()


def default_data(kind: str) -> dict[str, Any]:
    return copy.deepcopy(
        {
            "checklist": {"items": [], "hide_done": False, "show_progress": True},
            "image": {"image": "", "width": 0, "height": 0},
            "links": {"links": []},
            "code": {"language": "auto"},
            "countdown": {
                "target": "", "show_days": True, "show_hours": True, "show_minutes": True,
            },
            "markdown": {"preview": False},
        }.get(kind, {})
    )


@dataclass
class Note:
    id: str = field(default_factory=new_id)
    kind: str = "text"
    title: str = ""
    body: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    color: str = "#FFF0B8"
    style: str = "paper"
    opacity: float = 1.0
    font_family: str = "sans"
    font_size: int = 14
    align: str = "left"
    display_mode: str = "desktop"
    is_open: bool = True
    is_pinned: bool = False
    is_locked: bool = False
    is_collapsed: bool = False
    is_favorite: bool = False
    is_archived: bool = False
    is_deleted: bool = False
    deleted_at: float | None = None
    # -1 indica posição ainda não escolhida: a extensão encontra um lugar livre.
    x: int = -1
    y: int = -1
    width: int = 260
    height: int = 260
    monitor_connector: str = ""
    workspace_index: int = -1
    reminder_at: str = ""
    reminder_repeat: str = "none"
    reminder_day: int = 0
    reminder_snooze: str = ""
    reminder_fired: bool = False
    linked_path: str = ""
    created_at: float = field(default_factory=now)
    updated_at: float = field(default_factory=now)
    tags: list[str] = field(default_factory=list)

    @property
    def reminder_due(self) -> str:
        """Próximo disparo efetivo, considerando um adiamento em andamento."""
        if self.reminder_snooze:
            return self.reminder_snooze
        return "" if self.reminder_fired else self.reminder_at

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy({name: getattr(self, name) for name in REVISION_FIELDS})


FIELD_NAMES = tuple(item.name for item in fields(Note))
_CHOICES = {
    "kind": KINDS,
    "style": STYLES,
    "display_mode": DISPLAY_MODES,
    "align": ALIGNMENTS,
    "font_family": FONTS,
    "reminder_repeat": REPEATS,
}
_BOOLEANS = {name for name in FIELD_NAMES if name.startswith("is_")} | {"reminder_fired"}
_TEXTS = {"title", "body", "monitor_connector", "linked_path", "id"}
_DATES = {"reminder_at", "reminder_snooze"}


def clean_changes(changes: dict[str, Any]) -> dict[str, Any]:
    """Valida mudanças vindas de qualquer origem: interface, D-Bus ou arquivo importado."""
    from .palette import normalize_color

    result: dict[str, Any] = {}
    for name, value in changes.items():
        if name not in FIELD_NAMES:
            raise ValueError(f"campo desconhecido: {name}")
        if name in _CHOICES:
            if value not in _CHOICES[name]:
                raise ValueError(f"valor inválido para {name}")
        elif name in _BOOLEANS:
            value = bool(value)
        elif name in _TEXTS:
            if not isinstance(value, str):
                raise ValueError(f"{name} deve ser texto")
            # O SQLite aceita NUL, mas GTK e D-Bus truncariam o conteúdo nele.
            value = value.replace("\0", "")
        elif name in _DATES:
            value = datetime.fromisoformat(value).strftime("%Y-%m-%dT%H:%M") if value else ""
        elif name == "color":
            value = normalize_color(value)
        elif name == "opacity":
            value = round(min(1.0, max(MIN_OPACITY, float(value))), 2)
        elif name == "font_size":
            value = min(MAX_FONT, max(MIN_FONT, int(value)))
        elif name == "width":
            value = min(MAX_WIDTH, max(MIN_WIDTH, int(value)))
        elif name == "height":
            value = min(MAX_HEIGHT, max(MIN_HEIGHT, int(value)))
        elif name in ("x", "y", "workspace_index", "reminder_day"):
            value = int(value)
        elif name == "tags":
            value = clean_tags(value)
        elif name == "data":
            value = clean_data(value)
        elif name == "deleted_at":
            value = None if value is None else float(value)
        else:
            value = float(value)
        result[name] = value
    return result


def clean_data(value: Any) -> dict[str, Any]:
    """Garante a forma das listas e cores que a interface usa sem conferir."""
    from .palette import normalize_color

    if not isinstance(value, dict):
        raise ValueError("data deve ser um objeto")
    result = copy.deepcopy(value)
    for name, texts in (("items", ("id", "text")), ("links", ("id", "title", "url"))):
        if name in result:
            if not isinstance(result[name], list):
                raise ValueError(f"{name} deve ser uma lista")
            result[name] = [
                {**{key: str(entry.get(key, "")) for key in texts}, "done": bool(entry.get("done"))}
                if name == "items"
                else {key: str(entry.get(key, "")) for key in texts}
                for entry in result[name]
                if isinstance(entry, dict)
            ]
            for entry in result[name]:
                entry["id"] = entry["id"] or new_id()[:12]
    if "links" in result:
        from .content import normalize_url

        result["links"] = [
            {**link, "url": normalize_url(link["url"])} for link in result["links"] if link["url"]
        ]
    if result.get("terminal_color"):
        result["terminal_color"] = normalize_color(result["terminal_color"])
    if result.get("target"):
        result["target"] = datetime.fromisoformat(result["target"]).strftime("%Y-%m-%dT%H:%M")
    if "image" in result and "/" in str(result["image"]):
        raise ValueError("a imagem deve ser um nome da pasta interna")
    return result


def clean_tags(values: Any) -> list[str]:
    seen: dict[str, str] = {}
    for value in values:
        text = " ".join(str(value).replace("#", " ").replace(",", " ").split())[:40]
        if text:
            seen.setdefault(text.casefold(), text)
    return list(seen.values())


def new_item(text: str = "", done: bool = False) -> dict[str, Any]:
    return {"id": new_id()[:12], "text": text, "done": done}


def new_link(title: str, url: str) -> dict[str, str]:
    return {"id": new_id()[:12], "title": title, "url": url}


def progress(note: Note) -> tuple[int, int]:
    items = note.data.get("items", [])
    return sum(bool(item.get("done")) for item in items), len(items)


BUILTIN_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "compras", "name": _("Lista de compras"), "kind": "checklist",
        "title": _("Compras"), "color": "#DCEBD5",
        "data": {"items": [new_item(_("Frutas")), new_item(_("Pão")), new_item(_("Café"))],
                 "hide_done": False, "show_progress": True},
    },
    {
        "id": "reuniao", "name": _("Reunião"), "kind": "markdown",
        "title": _("Reunião"), "color": "#DCE9F7",
        "body": _("## Pauta\n\n- \n\n## Decisões\n\n- \n\n## Próximos passos\n\n- "),
    },
    {
        "id": "semana", "name": _("Plano da semana"), "kind": "checklist",
        "title": _("Esta semana"), "color": "#E7DFF5",
        "data": {"items": [new_item(day) for day in (
            _("Segunda"), _("Terça"), _("Quarta"), _("Quinta"), _("Sexta"))],
            "hide_done": False, "show_progress": True},
    },
    {
        "id": "leitura", "name": _("Anotação de leitura"), "kind": "text",
        "title": _("Leitura"), "color": "#F1E9DA", "font_family": "serif",
        "body": _("Livro:\nPágina:\n\nTrecho:\n\nPor que importa:\n"),
    },
]
