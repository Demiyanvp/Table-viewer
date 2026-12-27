"""Утилиты текста: декодирование файлов (utf-8/cp1251/utf-16), RTF, Markdown.

Всё здесь — только чтение исходных байтов.
"""

from __future__ import annotations

import re


def _looks_like_utf16le(data: bytes) -> bool:
    """Эвристика UTF-16LE без BOM: второй байт пары — служебный/малый."""
    if len(data) < 4 or len(data) % 2:
        return False
    sample = data[:4096]
    odd = sample[1::2]
    even = sample[0::2]
    odd_small = sum(1 for b in odd if b < 0x08) / max(1, len(odd))
    even_nonzero = sum(1 for b in even if b != 0) / max(1, len(even))
    return odd_small > 0.5 and even_nonzero > 0.5


def decode_bytes(data: bytes) -> str:
    """Декодирует текстовые байты: BOM -> utf-8 -> эвристика utf-16 -> cp1251.

    Порядок важен: произвольные байты cp1251 почти всегда «успешно»
    декодируются как utf-16, поэтому utf-16 без BOM пробуем только при
    характерном распределении старших байтов.
    """
    if not data:
        return ""
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return data.decode("utf-32", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except (UnicodeDecodeError, UnicodeError):
        pass
    if _looks_like_utf16le(data):
        try:
            return data.decode("utf-16le")
        except (UnicodeDecodeError, UnicodeError):
            pass
    return data.decode("cp1251", errors="replace")


# --- RTF -----------------------------------------------------------------

_RTF_SKIPPED_DESTINATIONS = {
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
    "header", "footer", "footnote", "annotation", "generator",
    "themedata", "colorschememapping", "latentstyles", "datastore",
}
_RTF_WORD_RE = re.compile(r"\\([a-zA-Z]+)(-?\d+)? ?|\\(.)|([{}])|([^\\{}]+)", re.S)


def rtf_to_text(data: bytes) -> str:
    """Минимальный, но честный RTF->текст: управляющие слова, \\par, \\'xx."""
    raw = decode_bytes(data)
    out: list[str] = []
    skip_depth = 0
    starred = False  # \* — служебное назначение, пропускаем группу
    i = 0
    n = len(raw)
    uc_skip = 1  # сколько символов пропускать после \uN (обычно 1 fallback-символ)
    while i < n:
        ch = raw[i]
        if ch == "{":
            i += 1
            starred = False
            # Посмотрим, не служебная ли это группа: {\* ...} или {\fonttbl ...}
            j = i
            if j < n and raw[j] == "\\" and j + 1 < n and raw[j + 1] == "*":
                starred = True
            elif j < n and raw[j] == "\\":
                m = re.match(r"\\([a-zA-Z]+)", raw[j:])
                if m and m.group(1) in _RTF_SKIPPED_DESTINATIONS:
                    starred = True
            if starred:
                skip_depth += 1
            continue
        if ch == "}":
            if skip_depth > 0:
                skip_depth -= 1
            i += 1
            continue
        if ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = raw[i]
            if nxt == "'":  # \'hh — байт в ANSI-кодировке (cp1251 для RU)
                hexpart = raw[i + 1 : i + 3]
                if skip_depth == 0 and len(hexpart) == 2:
                    try:
                        out.append(bytes([int(hexpart, 16)]).decode("cp1251"))
                    except ValueError:
                        out.append("�")
                i += 3
                continue
            if nxt in "\\{}":
                if skip_depth == 0:
                    out.append(nxt)
                i += 1
                continue
            if nxt in "\r\n":
                i += 1
                continue
            m = re.match(r"([a-zA-Z]+)(-?\d+)? ?", raw[i:])
            if m:
                word = m.group(1)
                arg = m.group(2)
                i += m.end()
                if skip_depth == 0:
                    if word == "par" or word == "line":
                        out.append("\n")
                    elif word == "tab":
                        out.append("\t")
                    elif word == "cell":
                        out.append("\t")
                    elif word == "row":
                        out.append("\n")
                    elif word == "uc" and arg:
                        try:
                            uc_skip = int(arg)
                        except ValueError:
                            pass
                    elif word == "u" and arg:
                        try:
                            out.append(chr(int(arg) & 0xFFFF))
                        except (ValueError, OverflowError):
                            pass
                        i += uc_skip
                continue
            i += 1
            continue
        if skip_depth == 0:
            out.append("\n" if ch in "\r\n" else ch)
        i += 1
    text = "".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + ("\n" if text.strip() else "")


# --- Markdown (очень компактный рендер в HTML для QTextEdit) --------------

_MD_INLINE = [
    (re.compile(r"`([^`]+)`"), r"<code>\1</code>"),
    (re.compile(r"\*\*([^*]+)\*\*"), r"<b>\1</b>"),
    (re.compile(r"__([^_]+)__"), r"<b>\1</b>"),
    (re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)"), r"<i>\1</i>"),
    (re.compile(r"(?<!_)_([^_\n]+)_(?!_)"), r"<i>\1</i>"),
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\(([^)]+)\)"), r"\1 (\2)"),
]


def _html_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def markdown_to_html(text: str) -> str:
    lines = text.splitlines()
    html: list[str] = []
    in_list = False
    in_code = False
    code_buf: list[str] = []

    def inline(s: str) -> str:
        s = _html_escape(s)
        for pattern, repl in _MD_INLINE:
            s = pattern.sub(repl, s)
        return s

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            html.append("</ul>")
            in_list = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            if in_code:
                html.append("<pre>" + _html_escape("\n".join(code_buf)) + "</pre>")
                code_buf = []
                in_code = False
            else:
                close_list()
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue
        heading = re.match(r"(#{1,6})\s+(.*)$", stripped)
        if heading:
            close_list()
            level = min(len(heading.group(1)) + 1, 5)
            html.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            continue
        if re.match(r"^([-*_])(\s*\1){2,}\s*$", stripped):
            close_list()
            html.append("<hr/>")
            continue
        item = re.match(r"^[-*+]\s+(.*)$", stripped) or re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if item:
            if not in_list:
                html.append("<ul>")
                in_list = True
            html.append(f"<li>{inline(item.group(1))}</li>")
            continue
        close_list()
        if stripped == "":
            continue
        if stripped.startswith(">"):
            html.append(f"<blockquote>{inline(stripped.lstrip('>').strip())}</blockquote>")
        else:
            html.append(f"<p>{inline(stripped)}</p>")
    if in_code and code_buf:
        html.append("<pre>" + _html_escape("\n".join(code_buf)) + "</pre>")
    close_list()
    return "\n".join(html)


def markdown_to_plain(text: str) -> str:
    """Плоский текст для поиска/миниатюр: заголовки и списки без разметки."""
    plain = markdown_to_html(text)
    plain = re.sub(r"<[^>]+>", " ", plain)
    import html as _html

    plain = _html.unescape(plain)
    return re.sub(r"[ \t]{2,}", " ", plain).strip()
