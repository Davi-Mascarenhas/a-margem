"""Leitura do conteúdo das notas: texto corrido, prévias, Markdown e código."""

import re
from datetime import datetime
from html import escape

from .i18n import _, ngettext
from .models import KIND_LABELS, Note

SAFE_SCHEMES = ("http", "https", "mailto", "ftp", "sftp", "tel", "geo", "magnet")


def normalize_url(value: str) -> str:
    """Aceita endereços digitados sem esquema e recusa esquemas que executam algo."""
    text = value.strip()
    if not text or re.search(r"\s", text):
        raise ValueError(_("Endereço inválido."))
    match = re.match(r"([a-zA-Z][a-zA-Z0-9+.-]*):(?!\d+(?:/|$))", text)
    if not match:
        if "@" in text and "/" not in text:
            return f"mailto:{text}"
        local = re.match(r"(?:localhost|127\.|192\.168\.|10\.)", text)
        return f"{'http' if local else 'https'}://{text}"
    if match[1].lower() not in SAFE_SCHEMES:
        raise ValueError(_("Este tipo de endereço não pode ser aberto."))
    return text


def display_title(note: Note) -> str:
    if note.title.strip():
        return note.title.strip()
    for line in plain_text(note).splitlines():
        text = line.strip("#*->` \t[]")
        if text:
            return text[:60]
    return KIND_LABELS[note.kind]


def plain_text(note: Note) -> str:
    """Conteúdo pronto para copiar, pesquisar e exportar como texto."""
    if note.kind == "checklist":
        return "\n".join(
            f"[{'x' if item['done'] else ' '}] {item['text']}" for item in note.data.get("items", [])
        )
    if note.kind == "links":
        return "\n".join(
            f"{link['title']}: {link['url']}" if link["title"] else link["url"]
            for link in note.data.get("links", [])
        )
    if note.kind == "countdown":
        target = note.data.get("target")
        parts = [note.body]
        if target:
            parts.insert(0, format_datetime(datetime.fromisoformat(target)))
        return "\n".join(part for part in parts if part)
    return note.body


def markdown_text(note: Note) -> str:
    if note.kind == "checklist":
        body = "\n".join(
            f"- [{'x' if item['done'] else ' '}] {item['text']}"
            for item in note.data.get("items", [])
        )
    elif note.kind == "links":
        body = "\n".join(
            f"- [{link['title'] or link['url']}](<{link['url']}>)"
            for link in note.data.get("links", [])
        )
    elif note.kind == "code":
        language = note.data.get("language", "")
        longest = max((len(run) for run in re.findall(r"`+", note.body)), default=0)
        fence = "`" * max(3, longest + 1)
        body = f"{fence}{'' if language == 'auto' else language}\n{note.body}\n{fence}"
    else:
        body = plain_text(note)
    title = f"# {note.title.strip()}\n\n" if note.title.strip() else ""
    return f"{title}{body}\n"


def fold(text: str) -> str:
    """Normaliza para busca sem distinguir maiúsculas nem acentos."""
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(character for character in decomposed if not unicodedata.combining(character))


def matches(note: Note, query: str) -> bool:
    haystack = fold(" ".join((note.title, plain_text(note), note.body, *note.tags)))
    return all(word in haystack for word in fold(query).split())


# Datas

MONTHS = tuple(_("jan fev mar abr mai jun jul ago set out nov dez").split())


def format_datetime(moment: datetime, reference: datetime | None = None) -> str:
    today = (reference or datetime.now()).date()
    days = (moment.date() - today).days
    time = moment.strftime("%H:%M")
    if days == 0:
        return _("hoje, {time}").format(time=time)
    if days == 1:
        return _("amanhã, {time}").format(time=time)
    if days == -1:
        return _("ontem, {time}").format(time=time)
    date = f"{moment.day} {MONTHS[moment.month - 1]}"
    if moment.year != today.year:
        date += f" {moment.year}"
    return f"{date}, {time}"


def countdown_parts(note: Note, reference: datetime | None = None) -> list[tuple[int, str]]:
    """Tempo restante nas unidades escolhidas; as ocultas somam-se à unidade seguinte."""
    target = note.data.get("target")
    if not target:
        return []
    remaining = datetime.fromisoformat(target) - (reference or datetime.now())
    # Arredonda para cima: faltando 30 segundos ainda falta 1 minuto.
    minutes = max(0, -int(-remaining.total_seconds() // 60))
    parts = []
    units = (
        ("show_days", 1440, lambda n: ngettext("dia", "dias", n)),
        ("show_hours", 60, lambda n: ngettext("hora", "horas", n)),
        ("show_minutes", 1, lambda n: ngettext("minuto", "minutos", n)),
    )
    enabled = [unit for unit in units if note.data.get(unit[0], True)] or [units[0]]
    for _name, size, label in enabled:
        amount, minutes = divmod(minutes, size)
        parts.append((amount, label(amount)))
    return parts


def countdown_finished(note: Note, reference: datetime | None = None) -> bool:
    target = note.data.get("target")
    return bool(target) and datetime.fromisoformat(target) <= (reference or datetime.now())


# Markdown

_INLINE = re.compile(
    r"(?P<code>`+)(?P<code_text>.+?)(?P=code)"
    r"|\[(?P<label>[^\]\n]+)\]\(<?(?P<url>[^)\s>]+)>?\)"
    r"|(?P<strong>\*\*|__)(?=\S)(?P<strong_text>.+?)(?<=\S)(?P=strong)"
    r"|~~(?=\S)(?P<strike>.+?)(?<=\S)~~"
    r"|(?<![\w*])\*(?=[^\s*])(?P<em>.+?)(?<=[^\s*])\*(?![\w*])"
    r"|(?<!\w)_(?=[^\s_])(?P<em2>.+?)(?<=[^\s_])_(?!\w)"
)
_HEADING_SIZES = {1: "155%", 2: "130%", 3: "115%"}


def _inline(text: str, links: bool) -> str:
    result, position = [], 0
    for match in _INLINE.finditer(text):
        result.append(escape(text[position:match.start()], quote=False))
        position = match.end()
        if match["code"]:
            result.append(f"<tt>{escape(match['code_text'].strip(), quote=False)}</tt>")
        elif match["label"]:
            label = _inline(match["label"], links)
            try:
                url = normalize_url(match["url"])
            except ValueError:
                result.append(label)
                continue
            # O Clutter não conhece <a>; lá o vínculo aparece apenas sublinhado.
            result.append(
                f'<a href="{escape(url)}">{label}</a>' if links else f"<u>{label}</u>"
            )
        elif match["strong"]:
            result.append(f"<b>{_inline(match['strong_text'], links)}</b>")
        elif match["strike"]:
            result.append(f"<s>{_inline(match['strike'], links)}</s>")
        else:
            result.append(f"<i>{_inline(match['em'] or match['em2'], links)}</i>")
    result.append(escape(text[position:], quote=False))
    return "".join(result)


def markdown_markup(source: str, links: bool = True) -> str:
    """Converte o Markdown de uma nota em marcação Pango, sem interpretar HTML."""
    lines, fence = [], ""
    for line in source.split("\n"):
        stripped = line.strip()
        marker = re.match(r"(`{3,}|~{3,})", stripped)
        if fence:
            if marker and stripped.startswith(fence) and not stripped.strip(fence[0]):
                fence = ""
            else:
                lines.append(f"<tt>{escape(line, quote=False)}</tt>")
            continue
        if marker:
            fence = marker[1]
            continue
        lines.append(_block(line, links))
    return "\n".join(lines)


def _block(line: str, links: bool) -> str:
    if match := re.match(r"\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$", line):
        size = _HEADING_SIZES.get(len(match[1]), "105%")
        return f'<span size="{size}"><b>{_inline(match[2], links)}</b></span>'
    if re.fullmatch(r"\s{0,3}([-*_])(\s*\1){2,}\s*", line):
        return '<span alpha="45%">────────</span>'
    if match := re.match(r"(\s*)[-*+]\s+\[([ xX])\]\s+(.*)", line):
        done = match[2] != " "
        text = _inline(match[3], links)
        return f"{match[1]}{'☑' if done else '☐'} {f'<s>{text}</s>' if done else text}"
    if match := re.match(r"(\s*)[-*+]\s+(.*)", line):
        return f"{match[1]}•  {_inline(match[2], links)}"
    if match := re.match(r"\s*>\s?(.*)", line):
        return f'<span alpha="75%">│ <i>{_inline(match[1], links)}</i></span>'
    return _inline(line, links)
