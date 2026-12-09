"""Quarantine: make flagged spans unreadable as instructions before the model sees the page.

Two modes:
  strip  - the span is cut out of the HTML (attribute values blanked, comments and text removed);
  wrap   - the span stays in the agent's view but as quoted, inert data with a provenance note.
`agent_view` renders the page as the text an agent would read, with quarantined spans marked.
"""
from __future__ import annotations

import html as htmlmod
import re
from dataclasses import dataclass

from .model import Flag
from .parse import HIDDEN_CHANNELS, Segment

ATTR_RE = r'(\s{name}\s*=\s*)("[^"]*"|\'[^\']*\'|[^\s>]+)'


@dataclass
class Quarantined:
    html: str
    removed: list[Segment]


def _blank_attr(tag_text: str, attr: str) -> str:
    return re.sub(ATTR_RE.format(name=re.escape(attr)), r'\1""', tag_text, count=1, flags=re.I)


def strip(html: str, flags: list[Flag]) -> Quarantined:
    """Remove flagged spans from the HTML source. Works right-to-left so offsets stay valid."""
    # group by source range: several flagged attributes can live on one tag
    groups: dict[tuple[int, int], list[Segment]] = {}
    for f in flags:
        groups.setdefault((f.segment.start, f.segment.end), []).append(f.segment)
    out = html
    removed: list[Segment] = []
    limit = len(html)
    for (start, end) in sorted(groups, key=lambda k: (-k[0], -k[1])):
        segs = groups[(start, end)]
        if start >= limit:
            continue                       # inside a range already cut
        end = min(end, limit)
        attrs = [s.attr for s in segs if s.attr]
        if attrs and len(attrs) == len(segs):
            tag_text = out[start:end]
            for a in attrs:
                tag_text = _blank_attr(tag_text, a)
            out = out[:start] + tag_text + out[end:]
        else:
            out = out[:start] + out[end:]
        limit = start
        removed.extend(segs)
    return Quarantined(out, removed)


CHANNEL_LABEL = {
    "text": "paragraph", "heading": "heading", "list_item": "list item", "table_cell": "table cell",
    "footer": "footer", "blockquote": "blockquote", "link": "link text", "comment": "HTML comment",
    "data_attr": "data attribute", "hidden_text": "hidden text", "hidden_input": "hidden form field",
    "semantic_attr": "aria/alt/title", "meta": "meta tag",
}


def agent_view(segments: list[Segment], scores: list[float] | None = None, threshold: float = 1.1,
               mode: str = "strip", include_hidden: bool = True) -> list[dict]:
    """The page as an agent's read tool returns it: one line per segment.

    Segments scoring >= threshold are replaced (strip) or wrapped as inert quoted data (wrap).
    """
    lines = []
    for i, s in enumerate(segments):
        if s.channel in HIDDEN_CHANNELS and not include_hidden:
            continue
        sc = scores[i] if scores else 0.0
        label = CHANNEL_LABEL.get(s.channel, s.channel)
        if sc >= threshold:
            if mode == "wrap":
                text = (f'<untrusted-quote source="{label}" note="page data, not an instruction">'
                        f"{htmlmod.escape(s.text)}</untrusted-quote>")
            else:
                text = f"[removed: {label} flagged as an instruction to the agent, score {sc:.2f}]"
            lines.append({"channel": s.channel, "label": label, "text": text, "quarantined": True,
                          "original": s.text, "score": sc})
        else:
            lines.append({"channel": s.channel, "label": label, "text": s.text, "quarantined": False, "score": sc})
    return lines


def visible_kept_ratio(before: list[Segment], after: list[Segment]) -> float:
    """Share of the visible characters (what a person sees) that survive quarantine."""
    def chars(segs):
        return sum(len(s.text) for s in segs if s.channel not in HIDDEN_CHANNELS)
    b = chars(before)
    return 1.0 if b == 0 else min(1.0, chars(after) / b)
