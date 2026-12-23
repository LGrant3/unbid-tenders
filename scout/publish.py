"""Stage 4. Join approved findings into site/tenders.json. Only no-bid work that isn't known to be gone."""
import json
from pathlib import Path
from .judge import DATA

GONE = {"awarded", "cancelled", "readvertised", "reserved", "review"}      # reserved: dealing only with named suppliers. review: a person must look first

def row(f):
    c = f.get("check") or {}
    closed = f.get("closed") or c.get("closed")
    return {"state": f["state"], "council": f["council"], "title": f.get("title") or "Untitled tender", "detail": f["summary"], "reference": f.get("reference"),
            "date": closed or f.get("decided"), "date_label": "Closed" if closed else "Council decision",
            "url": c.get("best_url") or f["url"], "checked": f.get("checked")}

def rows(findings):
    best = {}
    for f in findings:
        if f["verdict"] != "no_bids" or (f.get("check") or {}).get("now") in GONE: continue
        r = row(f)
        if not r["date"] or not r["url"].startswith("https://"): continue
        best.setdefault((r["council"], (r["reference"] or r["title"]).lower().replace(" ", "")), r)     # one row per tender
    return sorted(best.values(), key=lambda r: r["date"], reverse=True)

if __name__ == "__main__":
    out = rows(json.loads(p.read_text()) for p in sorted((DATA / "findings").glob("*.json")))
    Path("site/tenders.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(len(out), "tenders on the site")
