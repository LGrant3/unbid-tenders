"""Find sentences that look like "nobody bid" or "nothing awarded". Plain code, no tokens."""
import hashlib, re

THING = r"(?:tenders?|submissions?|offers?|bids?|quotations?|quotes?|responses?|proposals?|tenderers?|respondents?)"
NO_BID = re.compile(
    rf"\b(?:no|nil|zero)\s+(?:\w+[\s-]+){{0,2}}{THING}\s+(?:\w+\s+){{0,3}}(?:received|submitted|lodged|recorded)"
    rf"|\b(?:no|nil)\s+{THING}\s+received"
    rf"|(?:not|n't)\s+receive\s+any\s+(?:\w+\s+){{0,2}}{THING}"
    rf"|fail(?:ed|ure)\s+to\s+(?:attract|receive)\s+(?:any\s+)?(?:\w+\s+){{0,2}}{THING}"
    rf"|\bnot\s+attract\s+any\s+(?:\w+\s+){{0,2}}{THING}"
    rf"|{THING}\s+received\s*[:\-–]?\s*(?:nil|none|zero|0)\b", re.I)
NOT_AWARDED = re.compile(
    rf"(?:reject|declin|refus)\w*\s+(?:to\s+accept\s+)?(?:all|any|every)\s+(?:of\s+the\s+)?(?:\w+\s+){{0,2}}{THING}"
    rf"|\ball\s+(?:\w+\s+){{0,2}}{THING}\s+(?:\w+\s+){{0,3}}rejected"
    rf"|(?:does|do|did|to|resolves?\s+to)\s+not\s+(?:to\s+)?(?:accept|award)\s+(?:any|a|the)?\s*(?:of\s+the\s+)?(?:\w+\s+){{0,2}}(?:tenders?|submissions?|contract|offers?)"
    rf"|(?:tender|contract|rft\S*)\s+(?:was|is|be)?\s*not\s+awarded"
    rf"|\bnot\s+award\s+(?:rft|rfq|tender|contract)", re.I)
BUYING = re.compile(r"\b(?:RFT|RFQ|RFP|request for (?:tender|quot|proposal)|tender(?:s|ed|er|ing)?|procurement|vendorpanel|tenderlink|contractor)\b", re.I)
# "No submissions were received" is usually about planning applications, not tenders.
PLANNING = re.compile(r"development (?:application|approval)|planning (?:scheme|approval|consent)|neighbour|adjoining (?:land|owner)|local law|public (?:comment|consultation|submission)|rezon|structure plan|draft (?:policy|plan)|scheme amendment|differential rat|advertising period|clause 6[0-9]", re.I)
# Policy and tender-notice boilerplate, not events.
BOILER = re.compile(r"\b(?:if|where|when|should|unless|in the event|in cases?|may|reserves? the right|not bound|no obligation|whether)\b[^.;]{0,110}$", re.I)
# The regulations councils paste into almost every tender report.
LEGAL = re.compile(r"no late (?:tender|submission)|late tenders received|does? not accept (?:late )?(?:tender|submission)s? (?:by|via)|not accept late|all tenders that were not rejected|option \d\W{1,5}(?:that council )?(?:do )?(?:not award|declines)|no tender was submitted that met|either no (?:tender|bid)|no (?:acceptable|compliant) (?:tenders?|submissions?) ha(?:s|ve) been received|as alternative tenders|any tenders? that were not submitted|authority to (?:decline|reject|accept)|reserves the right|accept any tender\. • reject|hard copy", re.I)
TENDER_WORD = re.compile(r"tender|offer|bid|quot", re.I)
YEAR = re.compile(r"\b20[0-3]\d\b")

FY = re.compile(r"\b(?:20)?(\d\d)\s?[/-]\s?(?:20)?(\d\d)\b")

def newest_year(t):
    """Latest year named in a passage, counting financial years like 25/26. None if there is none."""
    ys = [int(y) for y in YEAR.findall(t)] + [2000 + int(b) for a, b in FY.findall(t) if int(b) == int(a) + 1]
    ys = [y for y in ys if y <= 2027]
    return max(ys) if ys else None

def clean(t):
    return re.sub(r"\s+", " ", t.replace("\u00ad", "")).strip()

def find(text, before=700, after=500, since=2025):
    """Return a list of candidates: {kind, phrase, snippet, key}."""
    text, out, last = clean(text), [], -10_000
    hits = [(m.start(), m.end(), "no_bids", m.group()) for m in NO_BID.finditer(text)]
    hits += [(m.start(), m.end(), "not_awarded", m.group()) for m in NOT_AWARDED.finditer(text)]
    for a, b, kind, phrase in sorted(hits):
        if a - last < 600:                      # same passage as the previous hit
            if kind == "no_bids" and out: out[-1]["kind"] = "no_bids"
            continue
        near, lead = text[max(0, a - 450):b + 300], text[max(0, a - 120):a]
        if BOILER.search(lead) or LEGAL.search(text[max(0, a - 45):b + 40]) or not BUYING.search(near): continue
        if not TENDER_WORD.search(phrase) and PLANNING.search(near): continue
        snippet = text[max(0, a - before):b + after]
        if (newest_year(snippet) or since) < since: continue
        key = hashlib.sha1(re.sub(r"\W+", "", text[max(0, a - 150):b + 150]).lower().encode()).hexdigest()[:12]
        out.append({"kind": kind, "phrase": phrase, "snippet": snippet, "key": key})
        last = a
    return out
