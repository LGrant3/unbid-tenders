"""Stage 1. Read council registers and minutes, keep only suspicious passages. Uses no tokens."""
import argparse, asyncio, heapq, json, os, re, time
from pathlib import Path
from urllib.parse import urljoin, urldefrag, unquote
import httpx
from .detect import find
from .fetch import Site, UA, opencities_meetings, parse_html, pdf_text

DATA, VERBOSE = Path("data"), "VERBOSE" in os.environ
TENDER = re.compile(r"tender|procure|\brf[tqpx]\b|quotation", re.I)
MEET = re.compile(r"minutes|council-?meeting|ordinary[- ]council|special[- ]council|past-?meeting|infocouncil|business[- ]paper|agendas? (?:and|&)|meetings?[-/ ](?:and-)?agenda", re.I)
JUNK = re.compile(r"policy|template|form\b|guide|delegat|annual-report|budget|mailto:|\.(?:jpe?g|png|docx?|xlsx?|zip|mp3|mp4)\b|/search|/news/|employment|facebook|live-?stream|public-question|declaration|historic|application|expression-of-interest-form|electors|audit|committee-minutes|[?&](?:order|sort)=|_AGN|_WEB|_ATT|_SUP|\.ics\b|youtube|_LATE|terms-and-cond|conditions-of|protect|invoic|code-of-conduct|christmas", re.I)
OLD = re.compile(r"\b(?:19\d\d|200\d|201\d|202[0-4])\b")

MINUTES = re.compile(r"minute|_MIN[_.]", re.I)

AGENCY = re.compile(r"supplier|contractor|governance|\bboard\b|business[- ]opportunit|publications|work(?:ing)?[- ]?with[- ]?us|doing[- ]business", re.I)
agencies = False      # set by --agencies: public bodies file things under other names than councils do

def agency_score(url, text, years):
    s = unquote(url) + " " + text; pdfish = ".pdf" in url.lower()
    if JUNK.search(s) or (OLD.search(s) and not any(y in s for y in years)): return None
    if pdfish: return 4 if re.search(r"business[- ]?paper", s, re.I) and any(y[:4] in s for y in years) else None
    return 4 if AGENCY.search(s) else None

def score(url, text, years):
    """Lower is read sooner. None means not worth reading."""
    s = unquote(url) + " " + text
    if JUNK.search(s): return None
    t, m = TENDER.search(s), MEET.search(s)
    if not (t or m): return None
    if "infocouncil.biz/open/" in url.lower() and not any(f"/open/{y[:4]}/" in url.lower() for y in years): return None
    if OLD.search(s) and not any(y in s for y in years): return None
    pdfish = ".pdf" in url.lower() or "/documents/" in url.lower()
    if "documentrenderer" in url: return 2
    if t: return 0 if re.search("register|closed|past|award", s, re.I) else 1
    if pdfish and re.search(r"attachment|appendi|confidential", s, re.I): return None
    if pdfish: return 3 if MINUTES.search(s) else None
    return 2 if any(y in s for y in years) or "past" in s.lower() else 4

# Pages many WA councils have but don't always link to from the home page.
USUAL = ["registers/tender", "tenders/", "council-meetings/past"]

async def scan(council, client, state, years, max_pages, max_pdfs, seconds):
    site, seen, queue, out, n = Site(client, council["home"], state), set(), [], [], {"html": 0, "pdf": 0, "known": 0, "error": 0}
    heapq.heappush(queue, (0, 0, 0, council["home"], ""))
    deadline = time.time() + seconds
    for extra in council.get("pages", []) + [council["home"] + u for u in USUAL]: heapq.heappush(queue, (0, 1, 1, extra, ""))
    count, tender_pages = 2, 0
    while queue and time.time() < deadline:
        pr, depth, _, url, label = heapq.heappop(queue)
        if url in seen: continue
        if pr == 1 and ".pdf" not in url.lower():      # single tender pages can number hundreds; after a dozen, read the minutes first
            tender_pages += 1
            if tender_pages > 12: heapq.heappush(queue, (5, depth, count + tender_pages, url, label)); continue
        seen.add(url)
        pdfish = ".pdf" in url.lower() or "/documents/" in url.lower()
        if n["pdf"] >= max_pdfs if pdfish else n["html"] >= max_pages: continue      # separate limits, so web pages never crowd out the minutes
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
            if "data-cvid" in body: links += opencities_meetings(body, url, years)
        for c in find(text) if changed and url != council["home"] else []:
            out.append({"council": council["name"], "state": council["state"], "url": url, "source": "register" if TENDER.search(url + label) else "minutes", **c})
        if depth >= 4: continue
        for href, t in links:
            try: u = urldefrag(urljoin(url, href.strip()))[0]
            except ValueError: continue
            u = re.sub(r"[?&]oc_lang=[\w-]+", "", u).replace("http://", "https://", 1)
            if u in seen or not u.startswith("http") or not site.same_site(u): continue
            p = score(u, t, years)
            if p is None and agencies: p = agency_score(u, t, years)
            if p is None: continue
            if p < 2 and ".pdf" not in u.lower() and n["html"] > 14: p = 5      # enough tender pages; read the minutes too
            count += 1
            seen_twice = u.lower().endswith((".htm", ".html")) and "infocouncil" in u
            if seen_twice: continue                # same minutes again as a web page
            heapq.heappush(queue, (p, depth + 1, count, u, t))
    return out, {"council": council["name"], **n, "left": len(queue), "found": len(out)}

async def main():
    a = argparse.ArgumentParser()
    a.add_argument("--unread", action="store_true", help="only councils never scanned, to finish a run that was cut off")
    a.add_argument("--again", action="store_true", help="only councils whose last scan read few minutes or ran out of pages")
    a.add_argument("--agencies", action="store_true", help="water utilities, ports and other public bodies instead of councils")
    a.add_argument("--only"); a.add_argument("--state", help="WA, NSW, QLD ..."); a.add_argument("--limit", type=int, default=0)
    a.add_argument("--pages", type=int, default=45); a.add_argument("--pdfs", type=int, default=18)
    a.add_argument("--seconds", type=int, default=420)
    a.add_argument("--years", default="2026,2025-12"); a.add_argument("--at-once", type=int, default=16)
    a = a.parse_args()
    global agencies; agencies = a.agencies
    councils = json.loads((DATA / ("agencies.json" if a.agencies else "councils.json")).read_text())
    if a.only: councils = [c for c in councils if a.only.lower() in c["name"].lower()]
    if a.unread:
        done = {r["council"] for r in json.loads((DATA / "scan_report.json").read_text()) if "failed" not in r}
        councils = [c for c in councils if c["name"] not in done]
    if a.again:
        thin = {r["council"] for r in json.loads((DATA / "scan_report.json").read_text()) if "failed" in r or r.get("pdf", 0) + r.get("known", 0) < 4 or (r["html"] >= 45 and r.get("left"))}
        councils = [c for c in councils if c["name"] in thin]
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
