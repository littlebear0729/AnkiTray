"""Convert rendered Anki card HTML into compact styled plain text for the popup.

The lightweight DOM walker keeps enough structure to:
- drop <style>/<script>/comments and Anki's [anki:play:...] placeholders,
- flatten blocks into consecutive lines (no blank lines),
- turn <ruby> furigana into inline 漢字（かんじ） fallback text and keep the
  base/reading pairs in ``StyledLine.segments`` so the popup can draw the
  reading above the base characters (real ruby),
- tag headword lines as ``word`` and metadata (word list / Eudic / deck level
  labels / section labels) as ``aux`` so the popup can draw the headword larger
  and bolder and metadata smaller and gray.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

_ANSWER_HR_RE = re.compile(r"<hr\b[^>]*\bid\s*=\s*[\"']?answer[\"']?[^>]*>", re.I)
_PLAY_RE = re.compile(r"\[anki:play:[^\]]*\]")


@dataclass(frozen=True)
class Segment:
    text: str
    reading: str = ""


@dataclass(frozen=True)
class StyledLine:
    text: str
    role: str = "normal"  # word | aux | normal
    segments: tuple[Segment, ...] = ()


# class tokens that mark the headword / metadata lines
_WORD_CLASSES = {
    "word",
    "vocabkanji",
    "vocabfurigana",
    "section_main",
}
_AUX_CLASSES = {
    "word-list",
    "eudic",
    "level",
    "top",
    "border",
    "vocabpitch",
    "tags",
}
# purely decorative nodes whose text should not be shown
_DROP_CLASSES = {"search", "feedback"}

_BLOCK_TAGS = {
    "div", "p", "li", "ul", "ol", "tr", "td", "th", "table", "thead", "tbody",
    "h1", "h2", "h3", "h4", "h5", "h6", "section", "header", "footer", "main",
    "article", "aside", "nav", "blockquote", "pre", "dt", "dd", "dl", "figure",
    "figcaption", "form", "fieldset",
}
_VOID_TAGS = {
    "br", "hr", "img", "meta", "link", "input", "source", "audio", "video",
    "embed", "object", "param", "track", "area", "base", "col", "wbr",
}
_SKIP_SUBTREE_TAGS = {"style", "script"}

_FONT_SIZE_RE = re.compile(r"font-size\s*:\s*(\d+(?:\.\d+)?)\s*(px|pt)?", re.I)


class _Node:
    __slots__ = ("tag", "classes", "role", "children")

    def __init__(self, tag: str, classes: set[str], role: str | None = None) -> None:
        self.tag = tag
        self.classes = classes
        self.role = role
        self.children: list[_Node | str] = []


def _role_from_classes(classes: set[str]) -> str | None:
    if classes & _WORD_CLASSES:
        return "word"
    if classes & _AUX_CLASSES:
        return "aux"
    return None


class _DomParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("root", set())
        self.stack: list[_Node] = [self.root]
        self._skip = 0

    def handle_starttag(self, tag, attrs) -> None:
        tag = tag.lower()
        if tag in _SKIP_SUBTREE_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        attr = dict(attrs)
        classes = {c.lower() for c in (attr.get("class") or "").split()}
        role = _role_from_classes(classes)
        if role is None:
            match = _FONT_SIZE_RE.search(attr.get("style") or "")
            if match:
                size = float(match.group(1))
                if (match.group(2) or "").lower() == "pt":
                    size *= 1.333
                if size >= 28:
                    role = "word"
        node = _Node(tag, classes, role)
        self.stack[-1].children.append(node)
        if tag not in _VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs) -> None:
        tag = tag.lower()
        if tag in _SKIP_SUBTREE_TAGS or self._skip:
            return
        attr = dict(attrs)
        classes = {c.lower() for c in (attr.get("class") or "").split()}
        node = _Node(tag, classes, _role_from_classes(classes))
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag) -> None:
        tag = tag.lower()
        if tag in _SKIP_SUBTREE_TAGS:
            if self._skip:
                self._skip -= 1
            return
        if self._skip:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data) -> None:
        if self._skip or not data:
            return
        text = _PLAY_RE.sub("", data)
        if text:
            self.stack[-1].children.append(text)


def _inline_text(node: _Node) -> str:
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, str):
            parts.append(child)
        elif child.tag == "ruby":
            parts.append(_ruby_text(child))
        elif child.tag in ("rt", "rp") or child.tag in _SKIP_SUBTREE_TAGS:
            continue
        else:
            parts.append(_inline_text(child))
    return "".join(parts)


def _ruby_segments(node: _Node) -> list[Segment]:
    base_parts: list[str] = []
    readings: list[str] = []
    for child in node.children:
        if isinstance(child, str):
            base_parts.append(child)
        elif child.tag == "rt":
            readings.append(_inline_text(child).strip())
        elif child.tag == "rp":
            continue
        elif child.tag == "ruby":
            base_parts.append(_ruby_text(child))
        else:
            base_parts.append(_inline_text(child))
    base = "".join(base_parts).strip()
    reading = "、".join(r for r in readings if r)
    if not reading or reading == base:
        return [Segment(base, "")]
    if not base:
        return [Segment(reading, "")]
    return [Segment(base, reading)]


def _ruby_text(node: _Node) -> str:
    base_parts: list[str] = []
    readings: list[str] = []
    for child in node.children:
        if isinstance(child, str):
            base_parts.append(child)
        elif child.tag == "rt":
            readings.append(_inline_text(child).strip())
        elif child.tag == "rp":
            continue
        elif child.tag == "ruby":
            base_parts.append(_ruby_text(child))
        else:
            base_parts.append(_inline_text(child))
    base = "".join(base_parts).strip()
    reading = "、".join(r for r in readings if r)
    if not reading or reading == base:
        return base
    if not base:
        return reading
    return f"{base}（{reading}）"


def render_styled_lines(html: str | None) -> tuple[StyledLine, ...]:
    """Parse rendered card HTML into compact styled lines."""
    if not html:
        return ()
    parser = _DomParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        # Fall back to a very conservative tag strip if malformed HTML breaks the parser.
        plain = re.sub(r"<(style|script)\b[^>]*>.*?</\1\s*>", "", html, flags=re.S | re.I)
        plain = _PLAY_RE.sub("", re.sub(r"<[^>]+>", "\n", plain))
        text = " ".join(plain.split())
        return (StyledLine(text, "normal"),) if text else ()

    lines: list[StyledLine] = []
    buf: list[Segment] = []

    def norm_space(value: str) -> str:
        return re.sub(r"[ \t\r\n\f\v]+", " ", value.replace("\xa0", " "))

    def flush(role: str) -> None:
        if not buf:
            return
        segs: list[Segment] = []
        for seg in buf:
            text = norm_space(seg.text)
            reading = norm_space(seg.reading).strip()
            if reading and not text.strip():
                text, reading = reading, ""
            if not text and not reading:
                continue
            if not reading and segs and not segs[-1].reading:
                segs[-1] = Segment(segs[-1].text + text, "")
            else:
                segs.append(Segment(text, reading))
        buf.clear()
        while segs and not segs[0].text.strip():
            segs.pop(0)
        while segs and not segs[-1].text.strip():
            segs.pop()
        if not segs:
            return
        segs[0] = Segment(segs[0].text.lstrip(), segs[0].reading)
        segs[-1] = Segment(segs[-1].text.rstrip(), segs[-1].reading)
        plain = "".join(
            f"{seg.text}（{seg.reading}）" if seg.reading else seg.text
            for seg in segs
        ).strip()
        if not plain:
            return
        has_ruby = any(seg.reading for seg in segs)
        lines.append(
            StyledLine(plain, role, tuple(segs) if has_ruby else ())
        )

    def walk(node: _Node, role: str) -> None:
        for child in node.children:
            if isinstance(child, str):
                buf.append(Segment(child.replace("\xa0", " "), ""))
                continue
            tag = child.tag
            if tag in _SKIP_SUBTREE_TAGS:
                continue
            if child.classes & _DROP_CLASSES:
                continue
            if tag == "br":
                flush(role)
                continue
            if tag == "hr":
                flush(role)
                continue
            if tag == "ruby":
                buf.extend(_ruby_segments(child))
                continue
            eff = child.role or role
            if tag in _BLOCK_TAGS:
                flush(role)
                walk(child, eff)
                flush(eff)
            else:
                walk(child, eff)

    walk(parser.root, "normal")
    flush("normal")
    return tuple(lines)


def strip_for_display(html: str | None) -> str:
    """Turn card HTML into compact plain text (lines joined with newlines)."""
    return "\n".join(line.text for line in render_styled_lines(html)).strip()


def answer_styled_lines(answer_html: str | None) -> tuple[tuple[StyledLine, ...], bool]:
    """Return styled answer lines and whether <hr id=answer> was present."""
    if not answer_html:
        return (), False
    match = _ANSWER_HR_RE.search(answer_html)
    if match:
        return render_styled_lines(answer_html[match.end() :]), True
    return render_styled_lines(answer_html), False


def answer_text_and_marker(answer_html: str | None) -> tuple[str, bool]:
    lines, has_marker = answer_styled_lines(answer_html)
    return "\n".join(line.text for line in lines).strip(), has_marker


def answer_text(answer_html: str | None) -> str:
    """Extract just the answer side from a rendered answer document."""
    return answer_text_and_marker(answer_html)[0]
