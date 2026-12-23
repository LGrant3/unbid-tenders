"""Stage 4. Join approved findings into site/tenders.json. Only work that isn't known to be gone."""
import json, re
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote
from .judge import DATA

GONE = {"awarded", "cancelled", "readvertised", "review"}      # review: a person must look first
# "reserved" means the buyer is dealing only with named suppliers. It was not awarded, but it isn't open to others, so it leaves the no-bids list.
DAYS_KEPT = 365      # The site says "past 12 months", so older tenders drop off both lists by themselves.

def kind(url):
    """What a link really opens, judged by the file name and not the folder it sits in."""
    if re.search(r"etender\.hpw\.qld|tenders\.(?:vic|tas)\.gov\.au|tendersonline\.nt", url): return "tender"
    path = unquote(url).split("?URL=")[-1].split("?")[0]; last = path.rstrip("/").rsplit("/", 1)[-1].removesuffix(".aspx")
    if re.search(r"tender[_-]register[_-](?:form|rft)", last, re.I): return "record"
    if re.search(r"agenda|business[-_ ]paper", last, re.I) and not re.search(r"minute", last, re.I): return "papers"
    if re.search(r"minute|_MIN[_.]", last, re.I) and "agendas" not in last: return "minutes"
    return "register" if re.search(r"regist|tender|submissions", path, re.I) else "source"

LABEL = {"tender": "View tender", "notice": "View tender notice", "record": "View tender record", "register": "View tender register",
         "minutes": "View council minutes", "papers": "View council meeting papers", "source": "View original source"}

def links(f, url):
    """The tender itself when it has a page. Otherwise the record the listing came from, named for what it is."""
    source = url + (f"#page={f['page']}" if f.get("page") else "")
    if not f.get("tender_url"): return {"url": source, "link": LABEL[kind(url)], "page": f.get("page"), "source": None, "source_link": None}
    return {"url": f["tender_url"], "link": LABEL[f.get("tender_kind", "tender")], "page": f.get("page"), "source": source, "source_link": LABEL[kind(url)]}

def row(f):
    c = f.get("check") or {}
    closed = f.get("closed") or c.get("closed")
    return {"state": f["state"], "council": f["council"], "title": f.get("title") or "Untitled tender", "detail": f["summary"], "reference": f.get("reference"),
            "date": closed or f.get("decided"), "date_label": "Closed" if closed else "Council decision",
            "no_bids": f["verdict"] == "no_bids" and c.get("now") != "reserved", "bids": "None" if f["verdict"] == "no_bids" else None,
            "since": "Negotiating directly" if c.get("now") == "reserved" else None,
            **links(f, f["url"] if f.get("page") else c.get("best_url") or f["url"]), "checked": f.get("checked")}

def rows(findings, today=None):
    """Everything not awarded. Rows with no_bids also appear in the no-bids list."""
    best, cut = {}, ((today or date.today()) - timedelta(DAYS_KEPT)).isoformat()
    for f in findings:
        if f["verdict"] not in ("no_bids", "not_awarded") or (f.get("check") or {}).get("now") in GONE: continue
        r = row(f)
        if not r["date"] or not r["url"].startswith("https://"): continue
        if max(r["date"], f.get("decided") or "") < cut: continue
        best.setdefault((r["council"], (r["reference"] or r["title"]).lower().replace(" ", "")), r)     # one row per tender
    return sorted(best.values(), key=lambda r: r["date"], reverse=True)

if __name__ == "__main__":
    out = rows(json.loads(p.read_text()) for p in sorted((DATA / "findings").glob("*.json")))
    Path("site/tenders.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(sum(r["no_bids"] for r in out), "with no bids,", len(out), "not awarded in total")
