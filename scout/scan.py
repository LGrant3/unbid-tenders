"""Stage 1. Read council registers and minutes, keep only suspicious passages. Uses no tokens."""
import argparse, asyncio, heapq, json, os, re, time
from pathlib import Path
from urllib.parse import urljoin, urldefrag, unquote
import httpx
from .detect import find
from .fetch import Site, UA, parse_html, pdf_text

DATA, VERBOSE = Path("data"), "VERBOSE" in os.environ
TENDER = re.compile(r"tender|procure|\brf[tqpx]\b|quotation", re.I)
MEET = re.compile(r"minutes|council-?meeting|ordinary[- ]council|special[- ]council|past-?meeting", re.I)
JUNK = re.compile(r"policy|template|form\b|guide|delegat|annual-report|budget|mailto:|\.(?:jpe?g|png|docx?|xlsx?|zip|mp3|mp4)\b|/search|/news/|employment|facebook|live-?stream|public-question|declaration|historic|application|expression-of-interest-form|electors|audit|committee-minutes|[?&](?:order|sort)=", re.I)
OLD = re.compile(r"\b(?:19\d\d|200\d|201\d|202[0-4])\b")

def score(url, text, years):
    """Lower is read sooner. None means not worth reading."""
    s = unquote(url) + " " + text
    if JUNK.search(s): return None
    t, m = TENDER.search(s), MEET.search(s)
    if not (t or m): return None
    if OLD.search(s) and not any(y in s for y in years): return None
    pdfish = ".pdf" in url.lower() or "/documents/" in url.lower()
    if t: return 0 if re.search("register|closed|past|award", s, re.I) else 1
    if pdfish and re.search(r"attachment|appendi|confidential", s, re.I): return None
    if pdfish: return 3 if "minute" in s.lower() else None
    return 2 if any(y in s for y in years) or "past" in s.lower() else 4

# Pages many WA councils have but don't always link to from the home page.
USUAL = ["registers/tender", "tenders/", "council-meetings/past"]

async def scan(council, client, state, years, max_pages, max_pdfs, seconds):
    site, seen, queue, out, n = Site(client, council["home"], state), set(), [], [], {"html": 0, "pdf": 0, "known": 0, "error": 0}
    heapq.heappush(queue, (0, 0, 0, council["home"], ""))
    deadline = time.time() + seconds
    for extra in council.get("pages", []) + [council["home"] + u for u in USUAL]: heapq.heappush(queue, (0, 1, 1, extra, ""))
    count, titles = 2, {}
    while queue and n["html"] < max_pages and time.time() < deadline:
        pr, depth, _, url, label = heapq.heappop(queue)
        if url in seen: continue
        seen.add(url)
        if (".pdf" in url.lower() or "/documents/" in url.lower()) and n["pdf"] >= max_pdfs: continue
        if state.get(url, {}).get("pdf") and not TENDER.search(url + label) and "unconfirmed" not in (url + label).lower(): n["known"] += 1; continue   # published minutes don't change
        t1 = time.time(); kind, body, changed = await site.get(url)
        if VERBOSE: print(f'  {time.time()-t1:5.1f}s p{pr} {kind} {url[-110:]}', flush=True)
        if kind == "error": n["error"] += 1; continue
        if kind in ("skip", "same"): continue
        if kind == "pdf":
            n["pdf"] += 1
            text, links = (await pdf_text(body, bool(TENDER.search(url))) if changed else ""), []
        else:
            n["html"] += 1
            text, links = parse_html(body)
        for c in find(text) if changed and url != council["home"] else []:
            out.append({"council": council["name"], "state": council["state"], "url": url, "source": "register" if TENDER.search(url + label) else "minutes", **c})
        if depth >= 4: continue
        for href, t in links:
            try: u = urldefrag(urljoin(url, href.strip()))[0]
            except ValueError: continue
            if u in seen or not u.startswith("http") or not site.same_site(u): continue
            p = score(u, t, years)
            if p is None: continue
            count += 1; heapq.heappush(queue, (p, depth + 1, count, u, t))
    return out, {"council": council["name"], **n, "left": len(queue), "found": len(out)}

async def main():
    a = argparse.ArgumentParser()
    a.add_argument("--only"); a.add_argument("--state", help="WA, NSW, QLD ..."); a.add_argument("--limit", type=int, default=0)
    a.add_argument("--pages", type=int, default=45); a.add_argument("--pdfs", type=int, default=18)
    a.add_argument("--seconds", type=int, default=420)
    a.add_argument("--years", default="2026,2025-12"); a.add_argument("--at-once", type=int, default=16)
    a = a.parse_args()
    councils = json.loads((DATA / "councils.json").read_text())
    if a.only: councils = [c for c in councils if a.only.lower() in c["name"].lower()]
    if a.state: councils = [c for c in councils if c["state"] == a.state.upper()]
    if a.limit: councils = councils[:a.limit]
    sp = DATA / "state.json"; state = json.loads(sp.read_text()) if sp.exists() else {}
    gate, found, report, t0 = asyncio.Semaphore(a.at_once), {}, [], time.time()
    jp, cp, rp = DATA / "judged.json", DATA / "candidates.json", DATA / "scan_report.json"
    judged = json.loads(jp.read_text()) if jp.exists() else {}
    waiting = {g["key"]: g for g in json.loads(cp.read_text())} if cp.exists() else {}
    old_report = {r["council"]: r for r in json.loads(rp.read_text())} if rp.exists() else {}
    def save():
        """After every council, so a run that is cut off loses nothing."""
        keep = {k: g for k, g in {**waiting, **found}.items() if k not in judged}
        cp.write_text(json.dumps(list(keep.values()), indent=1, ensure_ascii=False))
        rp.write_text(json.dumps(sorted({**old_report, **{r["council"]: r for r in report}}.values(), key=lambda r: r["council"]), indent=1))
        sp.write_text(json.dumps(state, indent=0))
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=40) as client:
        async def one(c):
            async with gate:
                try: got, rep = await asyncio.wait_for(scan(c, client, state, a.years.split(","), a.pages, a.pdfs, a.seconds), a.seconds + 120)
                except Exception as e: got, rep = [], {"council": c["name"], "failed": type(e).__name__}
            for g in got: found.setdefault(g["key"], g)
            report.append(rep); save(); print(json.dumps(rep), flush=True)
        await asyncio.gather(*map(one, councils))
    save()
    print(f"{len(councils)} councils, {sum(r.get('html',0) for r in report)} pages, {sum(r.get('pdf',0) for r in report)} new PDFs, {sum(r.get('known',0) for r in report)} already read, {len(found)} new passages, {time.time()-t0:.0f}s")

if __name__ == "__main__": asyncio.run(main())
