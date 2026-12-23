"""Stage 4. Join approved findings into site/tenders.json. Standard library only, so publishing needs no packages.

The text came from other people's websites, so every field is checked before it can reach the public page.

python -m scout.publish
"""

import hashlib
import re
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote

from .common import DATA, dump, load
from .safety import is_public_https

SITE = Path(__file__).resolve().parent.parent / "site"
STATES = {"ACT", "NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA"}
# Work that is known to be filled, dropped or listed again. "review" means a person must look first.
GONE = {"awarded", "cancelled", "readvertised", "review"}
# The site says "past 12 months", so older tenders drop off both lists by themselves.
DAYS_KEPT = 365
LABEL = {
    "tender": "View tender",
    "notice": "View tender notice",
    "record": "View tender record",
    "register": "View tender register",
    "minutes": "View council minutes",
    "papers": "View council meeting papers",
    "source": "View original source",
}
PORTALS = re.compile(r"etender\.hpw\.qld|tenders\.(?:vic|tas)\.gov\.au|tendersonline\.nt")


class Refused(ValueError):
    """The finding holds something that must not be published."""


def text(value, most=300):
    """Plain text on one line. Invisible and direction-changing characters are removed."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise Refused("text expected")
    value = "".join(
        " " if c.isspace() else c for c in value if c.isspace() or unicodedata.category(c)[0] != "C"
    )
    value = re.sub(r" {2,}", " ", value).strip()
    if len(value) > most:
        raise Refused(f"longer than {most} characters")
    return value


def day(value):
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise Refused(f"not a date: {value!r}") from None


def address(value):
    if not isinstance(value, str) or not is_public_https(value) or re.search(r"[\s<>\"'\\]", value):
        raise Refused("not a public https address")
    return value


def kind(url):
    """What a link really opens, judged by the file name and not the folder it sits in."""
    if PORTALS.search(url):
        return "tender"
    path = unquote(url).split("?URL=")[-1].split("?")[0]
    last = path.rstrip("/").rsplit("/", 1)[-1].removesuffix(".aspx")
    minutes = re.search(r"minute|_MIN[_.]", last, re.I)
    if re.search(r"tender[_-]register[_-](?:form|rft)", last, re.I):
        return "record"
    if re.search(r"agenda|business[-_ ]paper", last, re.I) and not re.search(r"minute", last, re.I):
        return "papers"
    if minutes and "agendas" not in last:
        return "minutes"
    return "register" if re.search(r"regist|tender|submissions", path, re.I) else "source"


def links(f, url):
    """The tender itself when it has a page. Otherwise the record it came from, named for what it is."""
    page = f.get("page")
    if page is not None and (type(page) is not int or page < 1):
        raise Refused("page is not a number")
    source = {"url": address(url) + (f"#page={page}" if page else ""), "link": LABEL[kind(url)]}
    if not f.get("tender_url"):
        return {**source, "page": page, "source": None, "source_link": None}
    return {
        "url": address(f["tender_url"]),
        "link": LABEL[f.get("tender_kind", "tender")],
        "page": page,
        "source": source["url"],
        "source_link": source["link"],
    }


def row(f):
    check = f.get("check") or {}
    closed, decided = day(f.get("closed") or check.get("closed")), day(f.get("decided"))
    # The buyer is dealing only with named suppliers. It wasn't awarded, but it isn't open to others either.
    reserved = check.get("now") == "reserved"
    if f["state"] not in STATES:
        raise Refused("unknown state")
    return {
        "state": f["state"],
        "council": text(f["council"], 120),
        "title": text(f.get("title")) or "Untitled tender",
        "detail": text(f["summary"], 600),
        "reference": text(f.get("reference"), 80),
        "date": closed or decided,
        "date_label": "Closed" if closed else "Council decision",
        "no_bids": f["verdict"] == "no_bids" and not reserved,
        "bids": "None" if f["verdict"] == "no_bids" else None,
        "since": "Negotiating directly" if reserved else None,
        **links(f, f["url"] if f.get("page") else check.get("best_url") or f["url"]),
        "checked": day(f.get("checked")),
    }


def rows(findings, today=None):
    """Everything not awarded, newest first. Rows with no_bids also appear in the no-bids list."""
    cut = ((today or date.today()) - timedelta(DAYS_KEPT)).isoformat()
    out = {}
    for f in findings:
        if f["verdict"] not in ("no_bids", "not_awarded") or (f.get("check") or {}).get("now") in GONE:
            continue
        try:
            r = row(f)
        except Refused as e:
            raise Refused(f"{f['council']}, {f.get('reference') or f.get('title')}: {e}") from None
        if r["date"] and max(r["date"], f.get("decided") or "") >= cut:
            same = (r["reference"] or r["title"]).lower().replace(" ", "")
            out.setdefault((r["council"], same), r)  # one row per tender
    return sorted(out.values(), key=lambda r: r["date"], reverse=True)


def stamp(page, folder=SITE):
    """Add each file's fingerprint to its address, so a browser never pairs a new page with an old saved style."""

    def fingerprint(m):
        digest = hashlib.sha256((folder / m[1]).read_bytes()).hexdigest()[:10]
        return f'"{m[1]}?v={digest}"'

    return re.sub(r'"(style\.css|app\.js)(?:\?v=\w+)?"', fingerprint, page)


def main():
    page = SITE / "index.html"
    page.write_text(stamp(page.read_text(encoding="utf-8")), encoding="utf-8")
    listed = rows(load(path) for path in sorted((DATA / "findings").glob("*.json")))
    dump(SITE / "tenders.json", listed)
    print(sum(r["no_bids"] for r in listed), "with no bids,", len(listed), "not awarded in total")


if __name__ == "__main__":
    main()
