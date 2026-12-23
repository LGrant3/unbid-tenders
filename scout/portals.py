"""Shared by the state portals (qbuild, nt, lists). Their records state the outcome outright, so code decides.

Anything that might have been re-advertised or awarded is saved as "review", which keeps it off the site until
a person looks.
"""

import hashlib
import re
from datetime import date

from bs4 import BeautifulSoup

from .common import DATA, dump, load, slug, squash
from .safety import is_public_https

# Words that say nothing about which job it is.
STOP = frozenset(
    """a an and at for in no of on or the to with building campus centre college consultancy consultant courthouse
    fee high mandatory months package period principal project proposal provision qld queensland rd region road
    school services site st stage state street visit works""".split()
)
SAME_JOB = 0.6


def soup_of(html):
    return BeautifulSoup(html, "lxml")


def clean(tag):
    """A tag's visible text on one line."""
    return re.sub(r"\s+", " ", tag.get_text(" ")).strip() if tag else ""


def words(title):
    return {w for w in re.findall(r"[a-z0-9]{3,}", title.lower()) if w not in STOP}


def overlap(a, b):
    x, y = words(a), words(b)
    return len(x & y) / min(len(x), len(y)) if x and y else 0


def similar(a, b):
    """True when two titles look like the same job.

    Deliberately loose, because a false match only means a person checks it. The same place name is enough, even
    if the work is described differently.
    """
    names = re.findall(r"[a-z]{4,}", a.lower())
    place = next((w for w in names if w not in STOP and w != "various"), None)
    return overlap(a, b) >= SAME_JOB or place in words(b)


def save(*, state, buyer, number, title, closed, summary, quote, url, verdict, decided=None, match=None):
    """Write one finding and return its status. A title, summary or status set by a person is kept."""
    if not is_public_https(url):
        raise ValueError(f"not a public address: {url[:120]}")
    path = DATA / "findings" / f"{slug(f'{state} {buyer.split(",")[0]} {number}')}.json"
    old = load(path, {})
    check = old.get("check") or {"now": "unknown"}
    cleared = {squash(c)[:70] for c in check.get("cleared", [])}  # matches a person has already ruled out
    if match and check["now"] == "unknown" and squash(match)[:70] not in cleared:
        check = {**check, "now": "review", "evidence": f"Possible match: {match}", "evidence_url": url}
    key = hashlib.sha1(f"{url}{number}".encode(), usedforsecurity=False).hexdigest()[:16]
    finding = {
        "key": key,
        "verdict": verdict,
        "reference": number,
        "title": old.get("title") or title,
        "closed": closed,
        "decided": decided,
        "summary": old.get("summary") or summary,
        "quote": quote,
        "council": buyer,
        "state": state,
        "url": url,
        "check": check,
        "checked": date.today().isoformat(),
    }
    dump(path, {**old, **finding})
    return check["now"]
