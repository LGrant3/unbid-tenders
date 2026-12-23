"""Work out which page of a long PDF a listing comes from, so people aren't left scrolling through council minutes.

python -m scout.links      # only fills in findings that are missing it
"""
import json, re, subprocess, time
import httpx
from .fetch import UA
from .judge import DATA, squash

def find_page(pages, quote, title, reference):
    """1-based page holding the quote. If the quote repeats, the page that also names this tender wins."""
    q, ref = squash(quote), re.sub(r"\W", "", reference or "").lower()
    words = [w for w in re.findall(r"[a-z]{4,}", title.lower()) if w not in ("tender", "council", "supply", "upgrade", "construction", "design", "services", "works")]
    best = None
    for i, text in enumerate(pages, 1):
        both = squash(text + " " + (pages[i] if i < len(pages) else "")); here = squash(text)
        if q not in both: continue
        flat = re.sub(r"\W", "", here).lower()
        rank = (len(ref) > 4 and ref in flat, sum(w in here.lower() for w in words), q in here)
        if best is None or rank > best[0]: best = (rank, i)
    return best[1] if best and (best[0][0] or best[0][1]) else None

def main():
    with httpx.Client(headers={"User-Agent": UA}, follow_redirects=True, timeout=120) as c:
        for p in sorted((DATA / "findings").glob("*.json")):
            f = json.loads(p.read_text())
            if "page" in f or not re.search(r"pdf|/documents/|agendas-and-minutes", f["url"], re.I): continue
            try: body = c.get(f["url"]).content
            except httpx.HTTPError as e: print("skipped", p.name, type(e).__name__); continue
            if body[:5] != b"%PDF-": continue
            text = subprocess.run(["pdftotext", "-q", "-", "-"], input=body, capture_output=True).stdout.decode("utf8", "replace")
            f["page"] = find_page(text.split("\f"), f["quote"], f["title"], f.get("reference")); time.sleep(0.3)
            p.write_text(json.dumps(f, indent=1, ensure_ascii=False)); print(f["page"], text.count("\f"), f["council"], "|", f["title"][:50])

if __name__ == "__main__": main()
