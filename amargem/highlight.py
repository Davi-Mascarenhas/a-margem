"""Realce de sintaxe leve, sem dependências, para as notas de código."""

import re
from functools import lru_cache
from html import escape

LANGUAGES = {
    "auto": "Automático",
    "none": "Sem realce",
    "python": "Python",
    "javascript": "JavaScript",
    "shell": "Shell",
    "c": "C / C++ / Rust / Java",
    "sql": "SQL",
    "html": "HTML / XML",
    "css": "CSS",
    "json": "JSON",
}
KEYWORDS = {
    "python": "and as assert async await break case class continue def del elif else except finally"
    " for from global if import in is lambda match nonlocal not or pass raise return try while with"
    " yield True False None self",
    "javascript": "async await break case catch class const continue default delete do else export"
    " extends finally for from function if import in instanceof interface let new of return static"
    " super switch this throw try type typeof var void while yield true false null undefined",
    "shell": "if then else elif fi for in do done while until case esac function return local export"
    " set unset source exit sudo echo cd",
    "c": "auto bool break case char class const continue default do double else enum extern false"
    " final float fn for if impl import include int let long match mod mut namespace new nullptr null"
    " package private protected pub public return self short signed sizeof static string struct"
    " switch template this throw trait true try typedef union unsigned use using virtual void while",
    "sql": "select from where insert into values update set delete create table index view drop alter"
    " add join left right inner outer on group by order having limit offset union all distinct as and"
    " or not null primary key references default in is like between exists case when then else end"
    " begin commit rollback with",
    "json": "true false null",
    "css": "",
    "html": "",
}
_NUMBER = r"\b(?:0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)\b"
_STRING = r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\''
_COMMENTS = {
    "python": r"\#[^\n]*",
    "shell": r"(?<!\S)\#[^\n]*",
    "javascript": r"//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)",
    "c": r"//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)",
    "sql": r"--[^\n]*|/\*[\s\S]*?(?:\*/|\Z)",
    "css": r"/\*[\s\S]*?(?:\*/|\Z)",
    "html": r"<!--[\s\S]*?(?:-->|\Z)",
}
# Tons claros e escuros com contraste conferido nos testes.
COLORS = {
    "light": {"comment": "#5F6457", "string": "#3F6212", "number": "#8A3A0A", "keyword": "#6B2F8A"},
    "dark": {"comment": "#A8A296", "string": "#B5CB8B", "number": "#E9B08A", "keyword": "#CDB4EA"},
}
# Acima disso o realce custaria mais do que ajuda em uma nota.
MAX_LENGTH = 40_000


@lru_cache(maxsize=None)
def _pattern(language: str) -> re.Pattern[str]:
    parts = []
    if comment := _COMMENTS.get(language):
        parts.append(f"(?P<comment>{comment})")
    strings = _STRING
    if language == "python":
        strings = r'"""[\s\S]*?(?:"""|\Z)|\'\'\'[\s\S]*?(?:\'\'\'|\Z)|' + strings
    elif language == "javascript":
        strings += r"|`(?:\\.|[^`\\])*`"
    parts.append(f"(?P<string>{strings})")
    if language == "html":
        parts.append(r"(?P<keyword></?[a-zA-Z][\w:-]*|/?>)")
    elif language == "css":
        parts.append(r"(?P<keyword>@[\w-]+|[\w-]+(?=\s*:[^:]))")
        parts.append(r"(?P<number>#[0-9a-fA-F]{3,8}\b|-?\d+(?:\.\d+)?(?:[a-z]+|%)?)")
    else:
        parts.append(f"(?P<number>{_NUMBER})")
        words = "|".join(KEYWORDS[language].split())
        parts.append(rf"(?P<keyword>(?<![\w.])(?:{words})(?!\w))")
    return re.compile("|".join(parts), re.IGNORECASE if language == "sql" else 0)


def detect(source: str) -> str:
    """Palpite barato pela aparência do código; na dúvida, não realça."""
    sample = source[:4000]
    checks = (
        ("shell", r"\A#!.*\b(?:ba|z)?sh\b|^\s*(?:sudo|apt|cd|git|npm|echo|export)\s"),
        ("json", r"\A\s*[\[{]\s*(?:\"|\[|\{|[\]}])"),
        ("html", r"\A\s*<(?:!DOCTYPE|\?xml|[a-zA-Z][\w-]*[\s>])"),
        ("sql", r"(?i)^\s*(?:select\s.+\sfrom|insert\s+into|create\s+table|update\s+\w+\s+set)\b"),
        ("python", r"^\s*(?:def \w+\(|class \w+.*:|from \S+ import |import \w+\s*$|\w+ = .+$(?!;))"),
        ("c", r"^\s*(?:#include|fn \w+|(?:public|private)\s|(?:int|void|char)\s+\w+\s*\()"),
        ("javascript", r"\b(?:const|let|var|function)\s+\w+|=>|console\.log"),
        ("css", r"^[^\n{]+\{\s*(?:\n\s*)?[\w-]+\s*:"),
    )
    scores = [(language, len(re.findall(pattern, sample, re.M))) for language, pattern in checks]
    language, score = max(scores, key=lambda item: item[1])
    return language if score else "none"


def spans(source: str, language: str = "auto") -> list[tuple[int, int, str]]:
    if len(source) > MAX_LENGTH:
        return []
    if language == "auto":
        language = detect(source)
    if language not in KEYWORDS:
        return []
    return [
        (match.start(), match.end(), match.lastgroup)
        for match in _pattern(language).finditer(source)
        if match.lastgroup
    ]


def markup(source: str, language: str, dark: bool) -> str:
    colors, result, position = COLORS["dark" if dark else "light"], [], 0
    for start, end, token in spans(source, language):
        result.append(escape(source[position:start], quote=False))
        result.append(
            f'<span foreground="{colors[token]}">{escape(source[start:end], quote=False)}</span>'
        )
        position = end
    result.append(escape(source[position:], quote=False))
    return "".join(result)
