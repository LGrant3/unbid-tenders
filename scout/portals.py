"""Shared by the state portals (nt.py, qbuild.py). These records state "no offers" outright, so code decides and no model is needed.
Anything that might have been re-advertised or awarded is saved as "review", which keeps it off the site until a person looks."""
import hashlib, json, re
from datetime import date
from .scan import DATA

STOP = set("the and for with of to in at a an on or qld queensland project works stage package no period months street st road rd region mandatory site visit building consultant consultancy state high school principal fee proposal courthouse college campus centre services provision period".split())

def words(title):
    return {w for w in re.findall(r"[a-z0-9]{3,}", title.lower()) if w not in STOP}

def overlap(a, b):
    x, y = words(a), words(b)
    return len(x & y) / min(len(x), len(y)) if x and y else 0

def similar(a, b):
    """True when two titles look like the same job. Deliberately loose: a false match only means a person checks it."""
    place = next((w for w in re.findall(r"[a-z]{4,}", a.lower()) if w not in STOP and w != "various"), None)
    return overlap(a, b) >= 0.6 or bool(place) and place in words(b)      # same site counts, even if the work is described differently

def save(state, buyer, number, title, closed, decided, summary, quote, url, match=None, verdict="no_bids"):
    """Write one finding. A title or status already set by a person is kept."""
    path = DATA / "findings" / (re.sub(r"[^a-z0-9]+", "-", f"{state} {buyer.split(',')[0]} {number}".lower()).strip("-") + ".json")
    old = json.loads(path.read_text()) if path.exists() else {}
    f = {"key": hashlib.sha1(f"{url}{number}".encode()).hexdigest()[:16], "verdict": verdict, "reference": number, "title": old.get("title") or title,
         "closed": closed, "decided": decided, "summary": old.get("summary") or summary, "quote": quote, "council": buyer, "state": state, "url": url,
         "check": old.get("check") or {"now": "unknown"}, "checked": date.today().isoformat()}
    if match and f["check"]["now"] == "unknown" and match not in f["check"].get("cleared", []):
        f["check"] = {**f["check"], "now": "review", "evidence": f"Possible match: {match}", "evidence_url": url}
    path.write_text(json.dumps(f, indent=1, ensure_ascii=False))
    return f["check"]["now"]
