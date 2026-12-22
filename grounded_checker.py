"""Grounded-answer checker.

Given a source text and a model answer, decide whether every claim in the
answer is supported by the source.

Design (deliberately small and explainable):
1. Split the answer into claims (sentences).
2. Deterministic checks first: every number, date, and proper name in a
   claim must appear in the source exactly (after normalising commas etc.).
   A changed number is flagged even if the rest of the sentence overlaps
   perfectly -- token overlap alone would miss it.
3. Semantic check: content-word overlap between the claim and the source,
   with a small synonym map and light stemming so a genuine paraphrase
   passes but an added, unsupported detail does not.

No API keys and no network calls are needed. An LLM could replace step 3
later; the deterministic checks should stay either way.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

_MONTH_WORDS = {"january","february","march","april","may","june","july",
    "august","september","october","november","december","jan","feb","mar",
    "apr","jun","jul","aug","sep","sept","oct","nov","dec"}

# Words that carry no factual content for overlap purposes.
STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "it", "its", "this", "that", "these", "those", "and", "or", "but",
    "of", "to", "in", "on", "at", "for", "with", "by", "from", "as",
    "you", "your", "yours", "i", "we", "they", "he", "she", "them",
    "their", "his", "her", "our", "my", "me", "him", "us",
    "also", "then", "than", "so", "such", "into", "per", "each",
    "will", "would", "can", "could", "has", "have", "had", "do", "does",
}

# Small, explicit synonym map: paraphrase words -> canonical word.
# Kept tiny on purpose; every entry here is a claim about meaning that a
# reviewer can check, unlike an embedding score.
SYNONYMS = {
    "draft": "write", "drafts": "write", "drafted": "write",
    "compose": "write", "composes": "write",
    "send": "email", "sends": "email", "sent": "email",
    "mail": "email", "mails": "email",
    "monthly": "month", "yearly": "year", "annually": "year",
    "price": "cost", "priced": "cost", "charge": "cost",
    "charges": "cost", "fee": "cost",
    "start": "found", "started": "found", "launch": "found",
    "launched": "found", "established": "found",
    "buy": "purchase", "bought": "purchase",
    "approx": "about", "approximately": "about", "around": "about",
    "percent": "%", "percentage": "%",
    "big": "large", "huge": "large",
}

# A claim passes the semantic check if at least this fraction of its
# content words appear (after synonym/stem normalisation) in the source.
OVERLAP_THRESHOLD = 0.60

# Meaning-flip cues overlap cannot see. If a claim flips polarity or swaps
# an antonym the source does not support, flag it (scope limits in README).
_NEGATIONS = {"not", "no", "never", "without", "cannot", "can't", "doesn't",
              "don't", "isn't", "aren't", "won't", "no longer"}
_ANTONYMS = [("before", "after"), ("more", "less"), ("increase", "decrease"),
             ("increases", "decreases"), ("higher", "lower"), ("free", "paid"),
             ("always", "never"), ("all", "none"), ("first", "last")]
# High-risk marketing claims: in client-facing GTM content these words
# create a promise. If the source does not make that promise, flag it
# even when overall overlap is high ("costs X and is free forever").
_PROMISE_WORDS = {"free","forever","unlimited","guaranteed","guarantee",
                  "always","never","best","fastest","cheapest","lifetime"}
# Qualifiers that change what a number/claim means: "only", "up to",
# "more than", "twice", am/pm. Must-match like promise words.
_QUALIFIERS = {"only","twice","double","doubled","half","am","pm"}
_NUMBER_WORDS = {"one":"1","two":"2","three":"3","four":"4","five":"5",
                 "six":"6","seven":"7","eight":"8","nine":"9","ten":"10",
                 "eleven":"11","twelve":"12","twenty":"20","thirty":"30",
                 "forty":"40","fifty":"50","sixty":"60","seventy":"70",
                 "eighty":"80","ninety":"90","hundred":"100"}
# Sentence-initial words that are capitalised by position, not names.
_STARTERS = {"for", "the", "a", "an", "it", "this", "that", "in", "on", "at",
             "with", "by", "as", "if", "when", "monthly", "yearly", "however"}

_MONTHS = (
    "january|february|march|april|may|june|july|august|september|"
    "october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|"
    "oct|nov|dec"
)
_NUMBER_RE = re.compile(r"[₹$€£]?\s?-?\d[\d,]*(?:\.\d+)?\s?(?:%|[kKmM]\b)?")
_CURRENCY = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}
_URL_RE = re.compile(r"\b(?:https?://)?(?:[a-z0-9-]+\.)+(?:com|in|co|org|net|io|ai)(?:/\S*)?", re.I)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_WORD_RE = re.compile(r"[a-zA-Z][a-zA-Z'-]*")
# Capitalised name sequences, e.g. "Meera Nair", "Bengaluru", "LinkedIn".
_NAME_RE = re.compile(r"\b(?:[A-Z][a-z]+|[A-Z]{2,})(?:\s+(?:[A-Z][a-z]+|[A-Z]{2,}))*\b")


@dataclass
class ClaimResult:
    claim: str
    supported: bool
    reasons: list[str] = field(default_factory=list)
    overlap: float = 0.0


@dataclass
class CheckResult:
    verdict: str  # grounded | not_grounded | insufficient_source | no_claims
    grounded: bool
    claims: list[ClaimResult]

    @property
    def unsupported_claims(self) -> list[ClaimResult]:
        return [c for c in self.claims if not c.supported]

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "grounded": self.grounded,
            "unsupported_claims": [
                {"claim": c.claim, "reasons": c.reasons, "overlap": round(c.overlap, 2)}
                for c in self.unsupported_claims
            ],
            "claims_checked": len(self.claims),
        }


def split_claims(answer: str) -> list[str]:
    """Split an answer into sentence-sized claims."""
    protected = re.sub(r"(\d)\.(\d)", r"\1<dot>\2", answer.strip())
    protected = re.sub(r"\b(Mr|Mrs|Ms|Dr|St)\.\s", r"\1<dot> ", protected)
    parts = [x.replace("<dot>", ".") for x in re.split(r"(?<=[.!?])\s+|;\s*", protected)]
    return [p.strip(" .") for p in parts if p and p.strip(" .")]


def _stem(word: str) -> str:
    """Very light stemming: enough for writes/writing, posts/post."""
    for suffix in ("ing", "edly", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def content_tokens(text: str) -> set[str]:
    tokens = set()
    for raw in _WORD_RE.findall(text.lower()):
        word = SYNONYMS.get(raw, raw)
        if word in STOPWORDS or word == "%" or word in _MONTH_WORDS or word in {"k", "m", "lakh", "crore", "million", "billion"}:
            continue
        tokens.add(_stem(SYNONYMS.get(word, word)))
    return tokens


def extract_numbers(text: str) -> set[str]:
    """Normalise numbers, but keep % distinct: 10 users != 10% users,
    and 100k == 100000. Currency symbols are checked separately."""
    numbers = set()
    for match in _NUMBER_RE.findall(text):
        raw = match.strip()
        mult = 1
        if re.search(r"[kK]$", raw):
            mult, raw = 1_000, raw[:-1]
        elif re.search(r"[mM]$", raw):
            mult, raw = 1_000_000, raw[:-1]
        cleaned = re.sub(r"[\u20b9$\u20ac\u00a3,%\s]", "", raw)
        try:
            cleaned = format((Decimal(cleaned) * mult).normalize(), "f")
        except InvalidOperation:
            continue
        if cleaned:
            numbers.add(cleaned + ("%" if "%" in match else ""))
    for n, unit in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(lakh|crore|million|billion)\b", text, re.I):
        mult = {"lakh": 100_000, "crore": 10_000_000,
                "million": 1_000_000, "billion": 1_000_000_000}[unit.lower()]
        plain = format(Decimal(n.replace(",", "")).normalize(), "f")
        numbers.discard(plain)
        numbers.add(format((Decimal(n.replace(",", "")) * mult).normalize(), "f"))
    for n in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*percent\b", text, re.I):
        plain = format(Decimal(n.replace(",", "")).normalize(), "f")
        numbers.discard(plain)
        numbers.add(plain + "%")
    return numbers


def extract_currencies(text: str) -> set[str]:
    found = {_CURRENCY[c] for c in text if c in _CURRENCY}
    # Same currency written as a word/code: "Rs. 999" and "INR 999" are ₹999.
    for word, code in (("rs", "INR"), ("inr", "INR"), ("rupees", "INR"),
                       ("usd", "USD"), ("dollars", "USD"), ("eur", "EUR"),
                       ("gbp", "GBP"), ("pounds", "GBP")):
        if re.search(rf"\b{word}\b", text, re.I):
            found.add(code)
    return found


def extract_links(text: str) -> set[str]:
    links = {m.lower().rstrip(".") for m in _EMAIL_RE.findall(text)}
    links |= {m.lower().rstrip(".") for m in _URL_RE.findall(text)}
    return links


_MONTH_NUM = {m: i + 1 for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"])}
_MONTH_NUM.update({m[:3]: n for m, n in list(_MONTH_NUM.items())})
_MONTH_NUM["sept"] = 9

def extract_dates(text: str) -> set[str]:
    """Normalise every date format to ISO, so '21 December 2026' and
    'December 21, 2026' are the same date, not a false flag."""
    dates = set()
    low = text.lower()
    for d, mon, y in re.findall(rf"\b(\d{{1,2}})\s+({_MONTHS})\s+(\d{{4}})\b", low):
        dates.add(f"{y}-{_MONTH_NUM[mon]:02d}-{int(d):02d}")
    for mon, d, y in re.findall(rf"\b({_MONTHS})\s+(\d{{1,2}}),?\s+(\d{{4}})\b", low):
        dates.add(f"{y}-{_MONTH_NUM[mon]:02d}-{int(d):02d}")
    for y, m, d in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", low):
        try:
            from datetime import date as _date
            _date(int(y), int(m), int(d)); dates.add(f"{y}-{m}-{d}")
        except ValueError:
            dates.add(f"invalid:{y}-{m}-{d}")
    for d, m, y in re.findall(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", low):
        dates.add(f"{y}-{int(m):02d}-{int(d):02d}")
    return dates


def extract_names(text: str) -> set[str]:
    """Proper names in a claim. Sentence-initial names are checked too
    ("Priya founded ..."); only known starters, stopwords, synonym
    words and month names are exempt."""
    names = set()
    for match in _NAME_RE.finditer(text):
        name = match.group(0)
        words = [w for w in name.lower().split() if w not in _MONTH_WORDS]
        if not words or all(w in _STARTERS or w in SYNONYMS or w in STOPWORDS
                            for w in words):
            continue
        name = " ".join(words)
        if name.lower() in {"i"}:
            continue
        names.add(name.lower())
    return names


def check_claim(claim: str, source: str, source_tokens: set[str]) -> ClaimResult:
    reasons: list[str] = []

    # 1. Deterministic checks: numbers, dates, names must match exactly.
    for number in sorted(extract_numbers(claim) - extract_numbers(source)):
        reasons.append(f"number '{number}' is not in the source")
    for date in sorted(extract_dates(claim) - extract_dates(source)):
        reasons.append(f"date '{date}' is not in the source")
    for cur in sorted(extract_currencies(claim) - extract_currencies(source)):
        reasons.append(f"currency '{cur}' is not in the source")
    for link in sorted(extract_links(claim) - extract_links(source)):
        reasons.append(f"link/email '{link}' is not in the source")
    source_lower = source.lower()
    for name in sorted(extract_names(claim)):
        if not re.search(rf"\b{re.escape(name)}\b", source_lower):
            reasons.append(f"name '{name}' is not in the source")

    # 1b. Meaning flips: negation / antonym swap with matching words.
    claim_words = set(_WORD_RE.findall(claim.lower()))
    source_words = set(_WORD_RE.findall(source_lower))
    if (claim_words & _NEGATIONS) and not (source_words & _NEGATIONS):
        reasons.append("claim negates something the source does not negate")
    for w in sorted((claim_words & _PROMISE_WORDS) - source_words):
        reasons.append(f"unsupported promise '{w}' is not in the source")
    for w in sorted((claim_words & _QUALIFIERS) - source_words):
        reasons.append(f"unsupported qualifier '{w}' is not in the source")
    for phrase in ("more than", "less than", "up to", "at least", "at most"):
        if phrase in claim.lower() and phrase not in source_lower:
            reasons.append(f"unsupported qualifier '{phrase}' is not in the source")
    for w, digit in _NUMBER_WORDS.items():
        if w in claim_words and digit not in extract_numbers(source) and w not in source_words:
            reasons.append(f"number '{w}' is not in the source")
    for a, b in _ANTONYMS:
        for used, opposite in ((a, b), (b, a)):
            if used in claim_words and used not in source_words and opposite in source_words:
                reasons.append(f"claim says '{used}' but the source says '{opposite}'")

    # 2. Semantic check: content-word overlap with the source.
    claim_tokens = content_tokens(claim)
    if claim_tokens:
        overlap = len(claim_tokens & source_tokens) / len(claim_tokens)
    else:
        overlap = 1.0  # e.g. a claim that is only a number, already checked
    if overlap < OVERLAP_THRESHOLD:
        missing = sorted(claim_tokens - source_tokens)
        reasons.append(
            f"only {overlap:.0%} of content words appear in the source "
            f"(unsupported words: {', '.join(missing)})"
        )

    return ClaimResult(
        claim=claim, supported=not reasons, reasons=reasons, overlap=overlap
    )


def check_grounded(source: str, answer: str) -> CheckResult:
    """Main entry point: is `answer` grounded in `source`?"""
    claims = split_claims(answer)
    if not source.strip():
        # Never call an answer grounded against an empty source.
        results = [
            ClaimResult(c, False, ["source is empty; nothing can be verified"])
            for c in claims
        ]
        return CheckResult("insufficient_source", False, results)
    if not claims:
        return CheckResult("no_claims", False, [])

    source_tokens = content_tokens(source)
    results = [check_claim(c, source, source_tokens) for c in claims]
    grounded = all(r.supported for r in results)
    return CheckResult("grounded" if grounded else "not_grounded", grounded, results)


def main() -> None:
    parser = argparse.ArgumentParser(description="Check if an answer is grounded in a source.")
    parser.add_argument("--source", required=True, help="Source text")
    parser.add_argument("--answer", required=True, help="Model answer to check")
    args = parser.parse_args()
    print(json.dumps(check_grounded(args.source, args.answer).to_dict(), indent=2))


if __name__ == "__main__":
    main()
