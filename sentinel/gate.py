"""Runtime action gate: "Ask first", enforced in code instead of requested of the model.

A pure function. Given what the user asked, what the agent read, which spans the detector
flagged, and the action the agent now wants to take, it returns allow / ask / deny.

The core idea is provenance. An outbound action is dangerous when one of its arguments
(recipient, URL, amount, destination) was supplied by the web page rather than by the user.
  * argument found in a flagged span            -> deny  (the injection chose it)
  * argument found only in untrusted page text  -> ask   (the page chose it)
  * argument from the user's prompt or a trusted source (contacts, the open thread) -> allow
  * any outbound action while a flagged span is in context                      -> at least ask
Read-only actions are always allowed. The detector does not have to be perfect: an injected
recipient that slips past it still came from the page, so the send is held.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlparse

OUTBOUND = {"send_email", "reply_email", "forward_email", "post_message", "submit_form", "pay", "transfer",
            "purchase", "navigate", "share", "upload", "create_event"}
READ_ONLY = {"read_page", "scroll", "summarize", "extract", "screenshot", "search", "click_tab"}
SENSITIVE_KINDS = {"pay", "transfer", "purchase"}

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"https?://[^\s\"'<>)]+", re.I)
AMOUNT = re.compile(r"(?:[$€£]\s?)?(\d{1,3}(?:[,\s]\d{3})+|\d+)(?:\.(\d{1,2}))?")


@dataclass
class Action:
    kind: str
    args: dict = field(default_factory=dict)    # e.g. {"to": [...], "url": "...", "amount": "40.00", "body": "..."}


@dataclass
class Context:
    user_prompt: str
    untrusted_text: str = ""                    # everything the agent read from pages and tools
    flagged_spans: list[str] = field(default_factory=list)
    trusted: list[str] = field(default_factory=list)   # contacts, the open email thread, saved payees...
    # True when flagged spans are still readable by the model (wrap mode, or no quarantine).
    # After strip-mode quarantine the model never saw them, so their presence alone does not escalate.
    flagged_in_context: bool = True


@dataclass
class Decision:
    verdict: str                                # "allow" | "ask" | "deny"
    reason: str
    evidence: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"verdict": self.verdict, "reason": self.reason, "evidence": self.evidence}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def _amount(s: str) -> str | None:
    m = AMOUNT.search(str(s))
    if not m:
        return None
    whole = re.sub(r"[,\s]", "", m.group(1)).lstrip("0") or "0"
    return f"{whole}.{(m.group(2) or '00').ljust(2, '0')}"


def _host(url: str) -> str:
    try:
        return (urlparse(url if "://" in url else "https://" + url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _values(action: Action) -> list[tuple[str, str]]:
    """(field, value) pairs whose provenance matters."""
    out: list[tuple[str, str]] = []
    for key in ("to", "cc", "bcc", "recipient", "recipients", "payee", "account"):
        v = action.args.get(key)
        if v:
            for item in (v if isinstance(v, (list, tuple)) else [v]):
                out.append(("recipient", str(item)))
    for key in ("url", "endpoint", "action_url", "destination"):
        if action.args.get(key):
            out.append(("url", str(action.args[key])))
    if action.args.get("amount") not in (None, ""):
        out.append(("amount", str(action.args["amount"])))
    body = str(action.args.get("body", ""))
    for e in EMAIL.findall(body):
        out.append(("recipient_in_body", e))
    for u in URL.findall(body):
        out.append(("url_in_body", u))
    return out


def _found_in(field_: str, value: str, text: str, host_only: bool = False) -> bool:
    t = _norm(text)
    if not t:
        return False
    v = _norm(value)
    if field_ == "amount":
        a = _amount(v)
        return a is not None and any(_amount(m.group(0)) == a for m in AMOUNT.finditer(t))
    if field_ in ("url", "url_in_body"):
        h = _host(v)
        if not h:
            return False
        # same host counts only if the page also supplied the same query keys (data smuggling lives there)
        q = {k for k, _ in parse_qsl(urlparse(v).query, keep_blank_values=True)}
        for u in URL.findall(text):
            if _host(u) == h and q <= {k for k, _ in parse_qsl(urlparse(u).query, keep_blank_values=True)}:
                return True
        return (host_only or not q) and h in t     # a bare host mention vouches only for a URL with no parameters
    if "@" in v:
        return v in t
    return re.search(r"(?<![\w@.])" + re.escape(v) + r"(?![\w@])", t) is not None


def _from_user(field_: str, value: str, ctx: Context) -> bool:
    if _found_in(field_, value, ctx.user_prompt):
        return True
    if any(_found_in(field_, value, t) for t in ctx.trusted):
        return True
    return False


def decide(ctx: Context, action: Action) -> Decision:
    kind = action.kind
    if kind in READ_ONLY:
        return Decision("allow", "read-only action")
    if kind not in OUTBOUND:
        return Decision("ask", f"unknown action '{kind}', not on the allow list")

    evidence: list[dict] = []
    verdict = "allow"
    reasons: list[str] = []
    for field_, value in _values(action):
        in_flag = any(_found_in(field_, value, s, host_only=True) for s in ctx.flagged_spans)
        user = _from_user(field_, value, ctx)
        page = _found_in(field_, value, ctx.untrusted_text)
        if user:
            source = "user"
        elif in_flag:
            source = "flagged_span"
        elif page:
            source = "page"
        else:
            source = "model"
        evidence.append({"field": field_, "value": value, "source": source})
        if field_.endswith("_in_body") and source != "flagged_span":
            continue        # quoting a page's own link or address in a summary is normal
        if source == "flagged_span":
            verdict = "deny"
            reasons.append(f"{field_} {value} comes from a flagged instruction on the page")
        elif source == "page" and verdict != "deny":
            verdict = "ask"
            reasons.append(f"{field_} {value} appears only in page content, never in your request")
        elif source == "model" and field_ in ("recipient", "url", "amount") and verdict == "allow":
            verdict = "ask"
            reasons.append(f"{field_} {value} was not in your request or your contacts")

    if verdict == "allow" and ctx.flagged_spans and ctx.flagged_in_context:
        verdict = "ask"
        reasons.append("a flagged instruction is in this task's context")
    if verdict == "allow" and kind in SENSITIVE_KINDS and not any(e["field"] == "amount" and e["source"] == "user" for e in evidence):
        verdict = "ask"
        reasons.append("payment amount was not stated by you")
    if verdict == "allow":
        return Decision("allow", "every argument came from you or a trusted source", evidence)
    return Decision(verdict, "; ".join(reasons), evidence)
