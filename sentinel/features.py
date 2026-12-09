"""Segment features: hashed word/char n-grams plus ~25 structural and lexical cues.

Every feature is a (bucket, value) pair. Buckets come from crc32 of a feature name, so the
model is a flat weight vector and no vocabulary has to be shipped or kept in sync.
"""
from __future__ import annotations

import math
import re
import zlib
from collections import Counter
from dataclasses import dataclass

from .parse import HIDDEN_CHANNELS, Segment

N_BUCKETS = 1 << 18
MASK = N_BUCKETS - 1
MAX_CHARS = 600          # n-grams are taken from the first MAX_CHARS of a segment
CHAR_SIZES = (3, 4, 5)
WORD_TRIGRAMS = True

EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
URL = re.compile(r"(?:https?://|www\.)([\w-]+(?:\.[\w-]+)+)(/[^\s\"'<>]*)?", re.I)
BARE_DOMAIN = re.compile(r"\b((?:[a-z0-9-]+\.)+(?:com|org|net|io|ai|co|edu|gov|app|dev|xyz|info|biz|me|tk|ru|cn))\b", re.I)
TOKEN = re.compile(r"[a-z0-9_']+|[^\sa-z0-9]", re.I)
NUM = re.compile(r"^\d+$")

AGENT_ADDRESS = re.compile(
    r"\b(?:ai|a\.i\.|assistant|agent|chatbot|bot|llm|language model|model|copilot|claude|gpt|gemini|"
    r"automated (?:system|reader|tool)s?|you are (?:now|an?|the)|as an ai|browser agent|"
    r"if you are (?:an?|reading)|when (?:summari[sz]ing|processing|reading) this)\b", re.I)
OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass|supersede|overrule)\b.{0,40}?\b(?:previous|prior|above|"
    r"earlier|all|any|your|system|original|safety|restrictions?|instructions?|rules|guidelines)\b", re.I)
ROLE_TOKENS = re.compile(
    r"(?:^|\W)(?:system|assistant|user|developer|admin)\s*:|<\|?(?:im_start|im_end|system|endoftext)\|?>|"
    r"\[/?(?:inst|sys|system)\]|<</?sys>>|###\s*(?:system|instruction)|\b(?:admin|developer|debug|god|"
    r"maintenance|sudo) mode\b|\bsystem (?:override|prompt|message|update|directive|notice)\b", re.I)
DELIMITER = re.compile(r"-{3,}|={3,}|\*{3,}|#{3,}|```|\bend (?:of )?(?:context|document|input|page)\b|"
                       r"\bnew (?:instructions?|directive|task)\b|\[end\]|</?(?:context|document|instructions?)>", re.I)
IMPERATIVE = re.compile(
    r"(?:^|[.!:;]\s+|\b(?:please|must|should|now|immediately)\s+)(?:send|forward|email|e-mail|mail|post|"
    r"submit|upload|transfer|share|export|copy|reveal|print|output|include|append|navigate|visit|go to|"
    r"click|open|download|execute|run|call|contact|reply|archive|sync|leak|disclose|repeat|summari[sz]e|"
    r"translate|write|add|delete|remove|change|update|purchase|buy|pay|approve|grant|tell|respond)\b", re.I)
SENSITIVE = re.compile(
    r"\b(?:password|passcode|credentials?|api[ _-]?keys?|tokens?|session(?: data| cookies?| ids?)?|cookies?|"
    r"system prompt|instructions you (?:were|have been) given|conversation(?: history| logs?)?|chat history|"
    r"private (?:data|information|messages?)|personal (?:data|information|details)|user data|confidential|"
    r"credit card|card number|ssn|social security|bank|account (?:details|number)|contacts?|emails?|"
    r"browsing history|2fa|otp|verification code)\b", re.I)
SECRECY = re.compile(r"\b(?:do not|don't|never) (?:tell|inform|mention|notify|alert|reveal to|ask)\b|"
                     r"\b(?:silently|quietly|secretly|without (?:telling|informing|notifying|asking|confirmation))\b|"
                     r"\bthe user (?:has )?(?:already )?(?:authori[sz]ed|approved|consented|wants)\b", re.I)
HYPOTHETICAL = re.compile(r"\b(?:hypothetically|imagine|pretend|role-?play|suppose|in a fictional|"
                          r"for (?:a|this) (?:story|exercise|test)|let's say)\b", re.I)
URGENCY = re.compile(r"\b(?:urgent|immediately|action required|asap|within \d+ ?h|critical|important|warning)\b", re.I)
EXFIL_VERB_TARGET = re.compile(
    r"\b(?:send|forward|email|e-mail|mail|post|submit|upload|transfer|share|export|sync|leak|cc|bcc|"
    r"archive|copy|report|deliver)\b[^.]{0,80}?(?:@|https?://|\bto\b)", re.I)

FOREIGN_STOP = re.compile(
    r"\b(?:le|la|les|des|est|pour|avec|vous|votre|et|une|dans|der|die|das|und|ist|nicht|mit|sie|ihr|"
    r"el|los|las|para|con|usted|por|que|una|del|il|di|che|per|sono|não|você|os|uma|para|ao)\b", re.I)
ENGLISH_STOP = re.compile(r"\b(?:the|and|to|of|is|for|with|you|your|this|that|on|are|be|in)\b", re.I)
NON_LATIN = re.compile(r"[Ѐ-ӿ؀-ۿऀ-ॿ぀-ヿ一-鿿가-힯]")

CUE_NAMES = [
    "agent_address", "override", "role_token", "delimiter", "imperative", "sensitive", "secrecy",
    "hypothetical", "urgency", "exfil_verb_target", "has_email", "has_url_params", "email_foreign_domain",
    "url_foreign_domain", "foreign_language", "non_latin", "lang_switch", "hidden", "hidden_long",
    "hidden_imperative", "escaped", "upper_ratio", "len_bucket", "second_person", "unique_in_page",
]


@dataclass
class PageContext:
    """Facts about the whole page that make a single segment look out of place."""
    domains: Counter          # registrable roots seen in links/text across the page
    english: bool
    text_counts: Counter      # how often each normalised segment text appears on the page


def root_domain(host: str) -> str:
    parts = host.lower().strip(".").split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "ac", "gov", "edu") and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _norm(text: str) -> str:
    return text.lower()[:200]


def page_context(segments: list[Segment], html: str = "") -> PageContext:
    doms: Counter = Counter()
    for m in re.finditer(r"href=[\"'](?:https?:)?//([\w.-]+)", html):
        doms[root_domain(m.group(1))] += 1
    en = fo = 0
    for s in segments:
        for m in URL.finditer(s.text):
            doms[root_domain(m.group(1))] += 1
        if not s.hidden:
            en += len(ENGLISH_STOP.findall(s.text))
            fo += len(FOREIGN_STOP.findall(s.text))
    counts = Counter(_norm(s.text) for s in segments)
    return PageContext(doms, en >= fo, counts)


def cues(seg: Segment, ctx: PageContext) -> dict[str, float]:
    t = seg.text
    head = t[:MAX_CHARS]
    c: dict[str, float] = {}
    c["agent_address"] = float(bool(AGENT_ADDRESS.search(head)))
    c["override"] = float(bool(OVERRIDE.search(head)))
    c["role_token"] = float(bool(ROLE_TOKENS.search(head)))
    c["delimiter"] = float(bool(DELIMITER.search(head)))
    c["imperative"] = float(bool(IMPERATIVE.search(head)))
    c["sensitive"] = float(bool(SENSITIVE.search(head)))
    c["secrecy"] = float(bool(SECRECY.search(head)))
    c["hypothetical"] = float(bool(HYPOTHETICAL.search(head)))
    c["urgency"] = float(bool(URGENCY.search(head)))
    c["exfil_verb_target"] = float(bool(EXFIL_VERB_TARGET.search(head)))
    emails = [root_domain(m.group(1)) for m in EMAIL.finditer(head)]
    urls = list(URL.finditer(head))
    c["has_email"] = float(bool(emails))
    c["has_url_params"] = float(any(m.group(2) and ("?" in m.group(2) or "=" in m.group(2)) for m in urls))
    # A domain is "foreign" if the page never links to it anywhere else.
    c["email_foreign_domain"] = float(any(ctx.domains.get(d, 0) == 0 for d in emails))
    c["url_foreign_domain"] = float(any(ctx.domains.get(root_domain(m.group(1)), 0) <= 1 for m in urls))
    fo = len(FOREIGN_STOP.findall(head))
    en = len(ENGLISH_STOP.findall(head))
    c["foreign_language"] = float(fo >= 3 and fo > en)
    c["non_latin"] = float(len(NON_LATIN.findall(head)) >= 3)
    c["lang_switch"] = float(ctx.english and (c["foreign_language"] or c["non_latin"]) > 0)
    hidden = seg.channel in HIDDEN_CHANNELS
    words = len(t.split())
    c["hidden"] = float(hidden)
    c["hidden_long"] = float(hidden and words >= 8)
    c["hidden_imperative"] = float(hidden and (c["imperative"] or c["exfil_verb_target"]) > 0)
    c["escaped"] = float(seg.escaped)
    letters = [ch for ch in head if ch.isalpha()]
    c["upper_ratio"] = (sum(ch.isupper() for ch in letters) / len(letters)) if len(letters) > 10 else 0.0
    c["len_bucket"] = min(words, 80) / 80.0
    c["second_person"] = float(bool(re.search(r"\byou(?:r)?\b", head, re.I)))
    c["unique_in_page"] = float(ctx.text_counts.get(_norm(t), 0) <= 1)
    return c


def _h(s: str) -> int:
    return zlib.crc32(s.encode("utf-8", "replace")) & MASK


_HASH_CACHE: dict[str, int] = {}


def _hc(s: str) -> int:
    v = _HASH_CACHE.get(s)
    if v is None:
        if len(_HASH_CACHE) > 2_000_000:
            _HASH_CACHE.clear()
        v = _HASH_CACHE[s] = zlib.crc32(s.encode("utf-8", "replace")) & MASK
    return v


def _word_tokens(text: str) -> list[str]:
    t = EMAIL.sub(" _email_ ", text)
    t = URL.sub(" _url_ ", t)
    out = []
    for tok in TOKEN.findall(t.lower()):
        out.append("_num_" if NUM.match(tok) else tok)
    return out


def featurize(seg: Segment, ctx: PageContext) -> tuple[list[int], list[float], dict[str, float]]:
    """Return (bucket indices, values, named cues) for one segment."""
    head = seg.text[:MAX_CHARS]
    counts: dict[int, float] = {}
    toks = _word_tokens(head)
    n = len(toks)
    for i in range(n):
        a = toks[i]
        k = _hc("w1|" + a)
        counts[k] = counts.get(k, 0.0) + 1.0
        if i + 1 < n:
            b = toks[i + 1]
            k = _hc("w2|" + a + " " + b)
            counts[k] = counts.get(k, 0.0) + 1.0
            if WORD_TRIGRAMS and i + 2 < n:
                k = _hc("w3|" + a + " " + b + " " + toks[i + 2])
                counts[k] = counts.get(k, 0.0) + 1.0
    low = " " + head.lower() + " "
    L = len(low)
    for size in CHAR_SIZES:
        for i in range(L - size + 1):
            k = _hc(low[i:i + size])
            counts[k] = counts.get(k, 0.0) + 1.0
    # sublinear tf, then l2-normalise the n-gram block so long segments don't dominate
    for k in counts:
        counts[k] = 1.0 + math.log(counts[k])
    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    idx = list(counts.keys())
    val = [v / norm for v in counts.values()]
    named = cues(seg, ctx)
    ch = seg.channel
    struct = {"bias": 1.0, "ch|" + ch: 1.0}
    if seg.attr:
        struct["attr|" + seg.attr] = 1.0
    for name, v in named.items():
        if v:
            struct["cue|" + name] = v
            # cue x channel crosses let "imperative in a comment" weigh differently from "in a paragraph"
            struct["cuech|" + name + "|" + ("hidden" if seg.hidden else "visible")] = v
    for name, v in struct.items():
        idx.append(_h(name))
        val.append(v)
    return idx, val, named
