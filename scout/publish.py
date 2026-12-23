"""Stage 4. Join approved findings into site/tenders.json. Only work that isn't known to be gone."""
import json
from datetime import date, timedelta
from pathlib import Path
from .judge import DATA

GONE = {"awarded", "cancelled", "readvertised", "review"}      # review: a person must look first
# "reserved" means the buyer is dealing only with named suppliers. It was not awarded, but it isn't open to others, so it leaves the no-bids list.
MONTHS_KEPT = 365      # days. A declined tender goes stale, so older ones drop off by themselves. No-bid tenders stay until they are known to be filled.

def row(f):
    c = f.get("check") or {}
    closed = f.get("closed") or c.get("closed")
    return {"state": f["state"], "council": f["council"], "title": f.get("title") or "Untitled tender", "detail": f["summary"], "reference": f.get("reference"),
            "date": closed or f.get("decided"), "date_label": "Closed" if closed else "Council decision",
            "no_bids": f["verdict"] == "no_bids" and c.get("now") != "reserved", "bids": "None" if f["verdict"] == "no_bids" else None,
            "since": "Negotiating directly" if c.get("now") == "reserved" else None,
            "url": c.get("best_url") or f["url"], "checked": f.get("checked")}

def rows(findings, today=None):
    """Everything not awarded. Rows with no_bids also appear in the no-bids list."""
    best, cut = {}, ((today or date.today()) - timedelta(MONTHS_KEPT)).isoformat()
    for f in findings:
        if f["verdict"] not in ("no_bids", "not_awarded") or (f.get("check") or {}).get("now") in GONE: continue
        r = row(f)
        if not r["date"] or not r["url"].startswith("https://"): continue
        if not r["no_bids"] and max(r["date"], f.get("decided") or "") < cut: continue
        best.setdefault((r["council"], (r["reference"] or r["title"]).lower().replace(" ", "")), r)     # one row per tender
    return sorted(best.values(), key=lambda r: r["date"], reverse=True)

if __name__ == "__main__":
    out = rows(json.loads(p.read_text()) for p in sorted((DATA / "findings").glob("*.json")))
    Path("site/tenders.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(sum(r["no_bids"] for r in out), "with no bids,", len(out), "not awarded in total")
