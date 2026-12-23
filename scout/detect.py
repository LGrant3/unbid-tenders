"""Find sentences that look like "nobody bid" or "nothing was awarded". Plain code, no model calls."""

import hashlib
import re
from datetime import date

from .common import worth_judging_from

THING = r"(?:tenders?|submissions?|offers?|bids?|quotations?|quotes?|responses?|proposals?|tenderers?|respondents?)"
NO_BID = re.compile(
    rf"\b(?:no|nil|zero)\s+(?:\w+[\s-]+){{0,2}}{THING}\s+(?:\w+\s+){{0,3}}(?:received|submitted|lodged|recorded)"
    rf"|\b(?:no|nil)\s+{THING}\s+received"
    rf"|(?:not|n't)\s+receive\s+any\s+(?:\w+\s+){{0,2}}{THING}"
    rf"|fail(?:ed|ure)\s+to\s+(?:attract|receive)\s+(?:any\s+)?(?:\w+\s+){{0,2}}{THING}"
    rf"|\bnot\s+attract\s+any\s+(?:\w+\s+){{0,2}}{THING}"
    rf"|{THING}\s+received\s*[:\-–]?\s*(?:nil|none|zero|0)\b",
    re.I,
)
NOT_AWARDED = re.compile(
    rf"(?:reject|declin|refus)\w*\s+(?:to\s+accept\s+)?(?:all|any|every)\s+(?:of\s+the\s+)?(?:\w+\s+){{0,2}}{THING}"
    rf"|\ball\s+(?:\w+\s+){{0,2}}{THING}\s+(?:\w+\s+){{0,3}}rejected"
    r"|(?:does|do|did|to|resolves?\s+to)\s+not\s+(?:to\s+)?(?:accept|award)\s+(?:any|a|the)?\s*(?:of\s+the\s+)?"
    r"(?:\w+\s+){0,2}(?:tenders?|submissions?|contract|offers?)"
    r"|(?:tender|contract|rft\S*)\s+(?:was|is|be)?\s*not\s+awarded"
    r"|\bnot\s+award\s+(?:rft|rfq|tender|contract)",
    re.I,
)
BUYING = re.compile(
    r"\b(?:RFT|RFQ|RFP|request for (?:tender|quot|proposal)|tender(?:s|ed|er|ing)?|procurement|vendorpanel"
    r"|tenderlink|contractor)\b",
    re.I,
)
# "No submissions were received" is usually about planning applications, not tenders.
PLANNING = re.compile(
    r"development (?:application|approval)|planning (?:scheme|approval|consent)|neighbour|adjoining (?:land|owner)"
    r"|local law|public (?:comment|consultation|submission)|rezon|structure plan|draft (?:policy|plan)"
    r"|scheme amendment|differential rat|advertising period|clause 6[0-9]",
    re.I,
)
# Wording that describes what might happen, not what did.
MAYBE = re.compile(
    r"\b(?:if|where|when|should|unless|in the event|in cases?|may|reserves? the right|not bound|no obligation"
    r"|whether)\b[^.;]{0,110}$",
    re.I,
)
# The regulations councils paste into almost every tender report.
LEGAL = re.compile(
    r"no late (?:tender|submission)|late tenders received"
    r"|does? not accept (?:late )?(?:tender|submission)s? (?:by|via)|not accept late"
    r"|all tenders that were not rejected|option \d\W{1,5}(?:that council )?(?:do )?(?:not award|declines)"
    r"|no tender was submitted that met|either no (?:tender|bid)"
    r"|no (?:acceptable|compliant) (?:tenders?|submissions?) ha(?:s|ve) been received|as alternative tenders"
    r"|any tenders? that were not submitted|authority to (?:decline|reject|accept)|reserves the right"
    r"|accept any tender\. • reject|hard copy|received from (?:local|regional)",
    re.I,
)
TENDER_WORD = re.compile(r"tender|offer|bid|quot", re.I)
ANOTHER_TENDER = re.compile(
    r"\b(?:rf[tqpx]|itt|eoi|vp|tender|contract|quotation)\W{0,3}(?:no\W+|number\W+)?\w*\d", re.I
)
YEAR = re.compile(r"\b20[0-3]\d\b")
# 26/5/26 and 26 May 26
SHORT_DATE = re.compile(
    r"\b\d{1,2}(?:/\d{1,2}/|[ -](?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[ -])(\d\d)\b", re.I
)
FINANCIAL_YEAR = re.compile(r"\b(?:20)?(\d\d)\s?[/-]\s?(?:20)?(\d\d)\b")

# Soft hyphens, terminal codes and invisible or direction-changing characters, which can hide text from a reader.
HIDDEN = re.compile(
    r"[\x00-\x08\x0e-\x1f\x7f-\x84\x86-\x9f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e007f]"
)

SAME_PASSAGE = 600  # characters
BEFORE, AFTER = 700, 500  # how much text around the phrase to keep


def newest_year(text):
    """Latest year named in a passage, counting financial years like 25/26. None if there is none."""
    years = [int(y) for y in YEAR.findall(text)]
    years += [2000 + int(y) for y in SHORT_DATE.findall(text)]
    years += [2000 + int(b) for a, b in FINANCIAL_YEAR.findall(text) if int(b) == int(a) + 1]
    return max((y for y in years if y <= date.today().year + 1), default=None)


def phrase_start(passage):
    """Where the suspicious phrase sits in its snippet, or -1."""
    text, phrase = passage["snippet"], passage["phrase"]
    # It normally starts BEFORE characters in. An earlier copy of the same words isn't the one meant.
    i = text.find(phrase, max(0, min(BEFORE, len(text)) - 5))
    return text.find(phrase) if i < 0 else i


def is_about(passage, reference):
    """True if this passage's phrase belongs to the tender with this number.

    Registers shift whenever a row is added, which makes old passages look new. The number must come shortly
    before the phrase, with no other tender's number in between.
    """
    if len(reference) < 5 or not re.search(r"\d", reference):
        return False
    end = max(0, phrase_start(passage))
    lead = passage["snippet"][max(0, end - 200) : end].lower()
    found, _, between = lead.rpartition(reference.lower())
    return bool(found or lead.startswith(reference.lower())) and not ANOTHER_TENDER.search(between)


def is_noise(text, start, end, phrase):
    """True for policy wording, regulations, planning matters and anything that isn't about buying."""
    near = text[max(0, start - 450) : end + 300]
    return bool(
        MAYBE.search(text[max(0, start - 120) : start])
        or LEGAL.search(text[max(0, start - 45) : end + 40])
        or not BUYING.search(near)
        or (not TENDER_WORD.search(phrase) and PLANNING.search(near))
    )


def find(text, since=None):
    """Return the suspicious passages in a document: [{kind, phrase, snippet, key}]."""
    since = since or worth_judging_from()
    text = re.sub(r"\s+", " ", HIDDEN.sub("", text)).strip()
    hits = [
        (m.start(), m.end(), kind, m.group())
        for kind, pattern in (("no_bids", NO_BID), ("not_awarded", NOT_AWARDED))
        for m in pattern.finditer(text)
    ]
    out, last = [], -SAME_PASSAGE
    for start, end, kind, phrase in sorted(hits):
        if start - last < SAME_PASSAGE:
            if kind == "no_bids" and out:
                out[-1]["kind"] = "no_bids"
            continue
        snippet = text[max(0, start - BEFORE) : end + AFTER]
        if is_noise(text, start, end, phrase) or (newest_year(snippet) or since) < since:
            continue
        # A label for spotting repeats, not a security measure.
        around = re.sub(r"\W+", "", text[max(0, start - 150) : end + 150]).lower()
        key = hashlib.sha1(around.encode(), usedforsecurity=False).hexdigest()[:12]
        out.append({"kind": kind, "phrase": phrase, "snippet": snippet, "key": key})
        last = start
    return out
