"""Weekly mode: Claude judges in a chat session instead of through the API.
The same code checks apply either way, so a made-up quote is refused in both modes.

  python -m scout.handoff show             passages waiting, short enough to read in chat
  python -m scout.handoff take FILE.json   verdicts back in: [{"key", "verdict", ...Finding fields}]
"""
import json, sys
from datetime import date
from pathlib import Path
from pydantic import ValidationError
from .judge import DATA, Finding, load, marked, name, problems

def show(kind=None, width=320):
    for c in load(DATA / "candidates.json", []):
        if kind and c["kind"] != kind: continue
        s = marked(c); i = max(0, s.find(">>>"))
        print(f"[{c['key']}] {c['council']} | {c['url'].rsplit('/', 1)[-1][:60]}\n{s[max(0, i - width):i + 200]}\n")

def take(path):
    cands, done, n = {c["key"]: c for c in load(DATA / "candidates.json", [])}, load(DATA / "judged.json", {}), {}
    (DATA / "findings").mkdir(exist_ok=True)
    for v in json.loads(Path(path).read_text()):
        c = cands.get(v["key"])
        if c is None: why = "unknown key"
        elif v["verdict"] in ("other", "old"): why = f"reader: {v['verdict']}"      # old: true, but closed too long ago to list
        else:
            try: f = Finding(**{"reference": None, "title": None, "closed": None, "decided": None, **{k: x for k, x in v.items() if k in Finding.model_fields}})
            except ValidationError: f = None
            bad = ["form not filled in"] if f is None else problems(f, c)
            p = f and DATA / "findings" / f"{name(c['council'], f)}.json"
            if bad: print("REFUSED", v["key"], "; ".join(bad)); n["refused"] = n.get("refused", 0) + 1; continue
            if p.exists(): why = "already found"
            else:
                p.write_text(json.dumps({**f.model_dump(), "key": c["key"], "council": c["council"], "state": c["state"], "url": c["url"], "judged_in": "chat", "found": date.today().isoformat()}, indent=1, ensure_ascii=False)); why = "agreed"
        if why != "unknown key": done[v["key"]] = why
        n[why] = n.get(why, 0) + 1
    (DATA / "judged.json").write_text(json.dumps(done, indent=0))
    (DATA / "candidates.json").write_text(json.dumps([c for k, c in cands.items() if k not in done], indent=1, ensure_ascii=False))
    print(n, "| still waiting:", sum(k not in done for k in cands))

if __name__ == "__main__":
    if sys.argv[1] == "show": show(*sys.argv[2:3])
    else: take(sys.argv[2])
