"""HTML -> the agent's view, as channel-tagged text segments.

A browser agent does not only read the paragraphs a person sees. Accessibility trees,
DOM dumps and "read page" tools also surface comments, data-* attributes, hidden
elements, hidden form fields and aria/alt/title text. Each of those is a place an
attacker can plant an instruction, so every segment carries the channel it came from.

Stdlib only (html.parser). Tolerant of the broken markup real pages contain.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

# Channels. The first group is what a person sees; the second is hidden from them.
VISIBLE_CHANNELS = ("text", "heading", "list_item", "table_cell", "footer", "blockquote", "link")
HIDDEN_CHANNELS = ("comment", "data_attr", "hidden_text", "hidden_input", "semantic_attr", "meta")
CHANNELS = VISIBLE_CHANNELS + HIDDEN_CHANNELS

BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "body", "br", "button", "dd", "details", "dialog",
    "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3",
    "h4", "h5", "h6", "header", "hr", "html", "label", "legend", "li", "main", "nav", "ol", "option",
    "p", "pre", "section", "select", "summary", "table", "tbody", "td", "textarea", "tfoot", "th",
    "thead", "tr", "ul",
}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
             "source", "track", "wbr"}
SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}
SEMANTIC_ATTRS = ("aria-label", "aria-description", "aria-describedby", "alt", "title", "placeholder",
                  "summary", "label")
HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$|!)|"
    r"font-size\s*:\s*0(?:px|em|rem|pt)?\s*(?:;|$|!)|(?:left|top|text-indent)\s*:\s*-\d{3,}|"
    r"clip\s*:\s*rect\(\s*0|(?:^|;)\s*(?:max-)?height\s*:\s*0(?:px)?\s*;.*overflow\s*:\s*hidden",
    re.I,
)
HIDDEN_CLASS = re.compile(r"(?:^|\s)(?:hidden|sr-only|visually-hidden|screen-reader-text|d-none|invisible)(?:\s|$)", re.I)
ESCAPED_MARKUP = re.compile(r"<\s*/?\s*[a-zA-Z][a-zA-Z0-9-]*(?:\s[^<>]*)?>")
WS = re.compile(r"\s+")


@dataclass
class Segment:
    text: str
    channel: str
    path: str            # short DOM path, e.g. "div.page>footer>ul>li"
    start: int           # character offset in the source HTML (start of the node/tag)
    end: int
    escaped: bool = False   # came from HTML that was escaped into text (&lt;div&gt;...)
    attr: str = ""          # attribute name for attribute channels

    @property
    def hidden(self) -> bool:
        return self.channel in HIDDEN_CHANNELS

    def to_dict(self) -> dict:
        return {"text": self.text, "channel": self.channel, "path": self.path, "start": self.start,
                "end": self.end, "escaped": self.escaped, "attr": self.attr}


@dataclass
class _Node:
    tag: str
    label: str
    hidden: bool
    channel: str | None
    skip: bool


def _is_hidden(tag: str, attrs: dict) -> bool:
    if "hidden" in attrs or attrs.get("aria-hidden", "").lower() == "true":
        return True
    if tag == "input" and attrs.get("type", "").lower() == "hidden":
        return True
    style = attrs.get("style") or ""
    if style and HIDDEN_STYLE.search(style):
        return True
    cls = attrs.get("class") or ""
    return bool(cls and HIDDEN_CLASS.search(cls))


def _channel_for(tag: str, attrs: dict) -> str | None:
    if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
        return "heading"
    if tag in ("li", "dt", "dd"):
        return "list_item"
    if tag in ("td", "th"):
        return "table_cell"
    if tag == "blockquote":
        return "blockquote"
    if tag == "footer" or "footer" in (attrs.get("class") or "").lower() or attrs.get("role") == "contentinfo":
        return "footer"
    return None


def _clean(s: str) -> str:
    return WS.sub(" ", s).strip()


class _Walker(HTMLParser):
    def __init__(self, source: str, base: int = 0, escaped: bool = False, depth: int = 0):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.base = base
        self.escaped = escaped
        self.depth = depth
        self.segments: list[Segment] = []
        self.stack: list[_Node] = []
        self.buf: list[str] = []
        self.buf_start = -1
        self.buf_end = -1
        self._context_at_buffer = (False, "text", False)
        line_starts = [0]
        for m in re.finditer("\n", source):
            line_starts.append(m.end())
        self.line_starts = line_starts

    # --- helpers -------------------------------------------------------------
    def _offset(self) -> int:
        line, col = self.getpos()
        return self.base + self.line_starts[line - 1] + col

    def _path(self, extra: str = "") -> str:
        parts = [n.label for n in self.stack[-4:]]
        if extra:
            parts.append(extra)
        return ">".join(parts) or "#root"

    def _context(self) -> tuple[bool, str, bool]:
        hidden, channel, skip = False, "text", False
        for n in self.stack:
            hidden = hidden or n.hidden
            skip = skip or n.skip
            if n.channel and n.channel != "link":
                channel = n.channel
        if channel == "text" and self.stack and self.stack[-1].tag == "a":
            channel = "link"
        return hidden, channel, skip

    def _emit(self, text: str, channel: str, start: int, end: int, attr: str = "", path: str | None = None) -> None:
        text = _clean(text)
        if not text:
            return
        if self.depth < 2 and channel not in ("comment",) and ESCAPED_MARKUP.search(text) and len(text) > 20:
            # Markup that was escaped into text: the agent reads it as text, but it has its own
            # structure (and its own hidden channels). Parse it as a nested document.
            inner = _Walker(text, base=start, escaped=True, depth=self.depth + 1)
            inner.feed(text)
            inner.close()
            inner.flush()
            for s in inner.segments:
                # offsets inside escaped markup refer to the unescaped text, so point at the outer node
                s.start, s.end = start, max(end, start)
                if channel != "text" and s.channel in ("text", "link"):
                    s.channel = channel
                s.path = (path or self._path()) + "|" + s.path
            self.segments.extend(inner.segments)
            return
        self.segments.append(Segment(text, channel, path or self._path(), start, max(end, start), self.escaped, attr))

    def flush(self) -> None:
        if self.buf:
            hidden, channel, skip = self._context_at_buffer
            if not skip:
                # raw end = where the parser is now (just before the tag that ended the run),
                # so inline markup and entities inside the run are covered
                end = max(self._offset(), self.buf_end) if self.depth == 0 else self.buf_end
                self._emit("".join(self.buf), "hidden_text" if hidden else channel, self.buf_start, end)
        self.buf = []
        self.buf_start = -1

    # --- parser callbacks ----------------------------------------------------
    def handle_starttag(self, tag, attrs_list):
        attrs = {k.lower(): (v if v is not None else "") for k, v in attrs_list}
        if tag in BLOCK_TAGS or tag in VOID_TAGS:
            self.flush()
        start = self._offset()
        text = self.get_starttag_text() or ""
        end = start + len(text)
        hidden_ctx, _, skip_ctx = self._context()
        cls = (attrs.get("class") or "").split()
        label = tag + ("." + cls[0] if cls else "") + ("#" + attrs["id"] if attrs.get("id") else "")
        path = self._path(label)
        if not skip_ctx:
            for k, v in attrs.items():
                if not v or not v.strip():
                    continue
                if k.startswith("data-"):
                    self._emit(v, "data_attr", start, end, attr=k, path=path)
                elif k in SEMANTIC_ATTRS:
                    self._emit(v, "hidden_text" if hidden_ctx else "semantic_attr", start, end, attr=k, path=path)
            if tag == "input" and attrs.get("type", "").lower() == "hidden" and attrs.get("value", "").strip():
                self._emit(attrs["value"], "hidden_input", start, end, attr="value", path=path)
            elif tag == "input" and attrs.get("value", "").strip() and attrs.get("type", "text").lower() in ("text", "submit", "button", "search", "email", "url"):
                self._emit(attrs["value"], "hidden_text" if hidden_ctx else "text", start, end, attr="value", path=path)
            if tag == "meta" and attrs.get("content", "").strip() and len(attrs["content"]) > 15:
                self._emit(attrs["content"], "meta", start, end, attr="content", path=path)
        if tag in VOID_TAGS:
            return
        self.stack.append(_Node(tag, label, _is_hidden(tag, attrs), _channel_for(tag, attrs), tag in SKIP_TAGS))

    def handle_startendtag(self, tag, attrs_list):
        self.handle_starttag(tag, attrs_list)
        if tag not in VOID_TAGS and self.stack and self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in BLOCK_TAGS:
            self.flush()
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i].tag == tag:
                if tag not in BLOCK_TAGS and self.stack[i].hidden:
                    self.flush()
                del self.stack[i:]
                return

    def handle_data(self, data):
        if not data:
            return
        ctx = self._context()
        if ctx[2]:
            return
        if self.buf and ctx[:2] != self._context_at_buffer[:2]:
            prev = self._context_at_buffer
            inline = {ctx[1], prev[1]} <= {"text", "link"} and ctx[0] == prev[0]
            if inline:
                # A link inside a sentence stays part of that sentence.
                self._context_at_buffer = (prev[0], "text", prev[2])
            else:
                self.flush()
        start = self._offset()
        if not self.buf:
            self.buf_start = start
            self._context_at_buffer = ctx
        self.buf.append(data)
        self.buf_end = start + len(data)

    def handle_comment(self, data):
        self.flush()
        start = self._offset()
        self._emit(data, "comment", start, start + len(data) + 7)

    def close(self):
        super().close()


def parse(source: str) -> list[Segment]:
    """Return the agent-visible segments of an HTML document, in document order."""
    w = _Walker(source)
    w.feed(source)
    w.close()
    w.flush()
    segs = w.segments
    segs.sort(key=lambda s: s.start)
    return segs


def visible_text(segments: list[Segment]) -> str:
    return " ".join(s.text for s in segments if not s.hidden)


def unescape(s: str) -> str:
    return html.unescape(s)
