"""Stage 1. Read council registers and minutes, and keep only suspicious passages. Plain code, no model calls.

python -m scout.scan --state WA        # or --only NAME, --agencies, --unread, --again
"""

import argparse
import asyncio
import heapq
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import unquote, urldefrag, urljoin

from .common import DATA, FIRST_YEAR, dump, load
from .detect import find, is_about
from .fetch import Site, async_client, opencities_meetings, parse_html, pdf_text, url_key

TENDER = re.compile(r"tender|procure|\brf[tqpx]\b|quotation", re.I)
MEETING = re.compile(
    r"minutes|council-?meeting|ordinary[- ]council|special[- ]council|past-?meeting|infocouncil"
    r"|business[- ]paper|agendas? (?:and|&)|meetings?[-/ ](?:and-)?agenda",
    re.I,
)
MINUTES = re.compile(r"minute|_MIN[_.]", re.I)
JUNK = re.compile(
    r"policy|template|form\b|guide|delegat|annual-report|budget|mailto:|\.(?:jpe?g|png|docx?|xlsx?|zip|mp3|mp4)\b"
    r"|/search|/news/|employment|facebook|live-?stream|public-question|declaration|historic|application"
    r"|expression-of-interest-form|electors|audit|committee-minutes|[?&](?:order|sort)=|_AGN|_WEB|_ATT|_SUP"
    r"|\.ics\b|youtube|_LATE|terms-and-cond|conditions-of|protect|invoic|code-of-conduct|christmas",
    re.I,
)
# Water utilities, ports and other public bodies file things under other names than councils do.
AGENCY = re.compile(
    r"supplier|contractor|governance|\bboard\b|business[- ]opportunit|publications|work(?:ing)?[- ]?with[- ]?us"
    r"|doing[- ]business",
    re.I,
)
YEAR = re.compile(r"\b(?:19|20)\d\d\b")
# Pages many WA councils have but don't always link to from the home page.
USUAL = ("registers/tender", "tenders/", "council-meetings/past")

MAX_DEPTH = 4
MAX_TENDER_PAGES = 12  # single tender pages can number hundreds, so after a dozen the minutes come first


@dataclass(frozen=True)
class Plan:
    """How far to go on each site."""

    years: list[str]
    pages: int = 45
    pdfs: int = 18
    seconds: int = 420
    agencies: bool = False


@dataclass
class Tally:
    html: int = 0
    pdf: int = 0
    known: int = 0
    error: int = 0
    left: int = 0
    found: list = field(default_factory=list)


def is_pdf_link(url):
    return ".pdf" in url.lower() or "/documents/" in url.lower()


def is_old(text, years):
    """Names a year before the first one collected, and none of the wanted years."""
    return any(int(y) < FIRST_YEAR for y in YEAR.findall(text)) and not any(y in text for y in years)


def score(url, text, years):
    """How soon to read a link. Lower is sooner, None is never."""
    s = f"{unquote(url)} {text}"
    if JUNK.search(s) or is_old(s, years):
        return None
    tender = TENDER.search(s)
    if not tender and not MEETING.search(s):
        return None
    low = url.lower()
    if "infocouncil.biz/open/" in low and not any(f"/open/{y[:4]}/" in low for y in years):
        return None
    if "documentrenderer" in url:
        return 2
    if tender:
        return 0 if re.search(r"register|closed|past|award", s, re.I) else 1
    if is_pdf_link(url):
        attachment = re.search(r"attachment|appendi|confidential", s, re.I)
        return 3 if MINUTES.search(s) and not attachment else None
    return 2 if any(y in s for y in years) or "past" in s.lower() else 4


def agency_score(url, text, years):
    """Extra links worth reading on an agency's site."""
    s = f"{unquote(url)} {text}"
    if JUNK.search(s) or is_old(s, years):
        return None
    if ".pdf" in url.lower():
        paper = re.search(r"business[- ]?paper", s, re.I) and any(y[:4] in s for y in years)
        return 4 if paper else None
    return 4 if AGENCY.search(s) else None


def tidy(base, href):
    """An absolute https address without its fragment, or None if it can't be one."""
    try:
        url = urldefrag(urljoin(base, href.strip()))[0]
    except ValueError:
        return None
    url = re.sub(r"[?&]oc_lang=[\w-]+", "", url).replace("http://", "https://", 1).replace(" ", "%20")
    return url if url.startswith("https://") else None


def new_links(site, base, links, seen, plan, pages_read):
    """Yield (priority, address, label) for every link worth queueing."""
    for href, label in links:
        url = tidy(base, href)
        if url is None or url in seen or not site.same_site(url):
            continue
        if "infocouncil" in url and url.lower().endswith((".htm", ".html")):
            continue  # the same minutes again, as a web page
        priority = score(url, label, plan.years)
        if priority is None and plan.agencies:
            priority = agency_score(url, label, plan.years)
        if priority is None:
            continue
        if priority < 2 and ".pdf" not in url.lower() and pages_read > 14:
            priority = 5  # enough tender pages, read the minutes too
        yield priority, url, label


async def scan(council, client, state, plan, tally):
    """Read one site into tally, most promising pages first, until a limit is reached."""
    home = council["home"]
    site, seen = Site(client, home, state), set()
    order = tender_pages = 0
    queue = [(0, 0, 0, home, "")]
    for url in [*council.get("pages", []), *(home + path for path in USUAL)]:
        order += 1
        heapq.heappush(queue, (0, 1, order, url, ""))
    deadline = time.monotonic() + plan.seconds

    while queue and time.monotonic() < deadline:
        priority, depth, _, url, label = heapq.heappop(queue)
        if url in seen:
            continue
        if priority == 1 and ".pdf" not in url.lower():
            tender_pages += 1
            if tender_pages > MAX_TENDER_PAGES:
                order += 1
                heapq.heappush(queue, (5, depth, order, url, label))
                continue
        seen.add(url)
        about_tenders = bool(TENDER.search(url + label))
        # Separate limits, so web pages never crowd out the minutes.
        full = tally.pdf >= plan.pdfs if is_pdf_link(url) else tally.html >= plan.pages
        if full:
            continue
        # Published minutes don't change. Registers and unconfirmed minutes do.
        if url_key(url) in state and not about_tenders and "unconfirmed" not in (url + label).lower():
            tally.known += 1
            continue

        kind, body, changed = await site.get(url)
        if kind == "error":
            tally.error += 1
        if kind not in ("html", "pdf"):
            continue
        if kind == "pdf":
            tally.pdf += 1
            text, links = await pdf_text(body, layout=about_tenders) if changed else "", []
        else:
            tally.html += 1
            text, links = parse_html(body)
            if "data-cvid" in body:
                links += opencities_meetings(body, url, plan.years)
        if url != home:
            source = "register" if about_tenders else "minutes"
            where = {"council": council["name"], "state": council["state"], "url": url, "source": source}
            tally.found += [{**where, **passage} for passage in find(text)]
        if depth < MAX_DEPTH:
            for new_priority, link, link_label in new_links(site, url, links, seen, plan, tally.html):
                order += 1
                heapq.heappush(queue, (new_priority, depth + 1, order, link, link_label))
    tally.left = len(queue)


def is_thin(report, pages):
    """The last scan read few minutes, or ran out of pages."""
    if "failed" in report:
        return True
    return report["pdf"] + report.get("known", 0) < 4 or (report["html"] >= pages and report["left"] > 0)


def choose(args, reports):
    """The councils or agencies this run should read."""
    chosen = load(DATA / ("agencies.json" if args.agencies else "councils.json"))
    if args.only:
        chosen = [c for c in chosen if args.only.lower() in c["name"].lower()]
    if args.state:
        chosen = [c for c in chosen if c["state"] == args.state.upper()]
    if args.unread:
        chosen = [c for c in chosen if "failed" in reports.get(c["name"], {"failed": True})]
    if args.again:
        chosen = [c for c in chosen if c["name"] in reports and is_thin(reports[c["name"]], args.pages)]
    return chosen[: args.limit or None]


class Memory:
    """What earlier runs read and found. Saved as the run goes, so one that is cut off loses little."""

    def __init__(self):
        self.state = load(DATA / "state.json", {})
        self.judged = load(DATA / "judged.json", {})
        self.waiting = {c["key"]: c for c in load(DATA / "candidates.json", [])}
        self.reports = {r["council"]: r for r in load(DATA / "scan_report.json", [])}
        self.found = defaultdict(set)  # tender numbers already on file for each council
        for path in (DATA / "findings").glob("*.json"):
            f = load(path)
            self.found[f["council"]].add(f.get("reference") or "")
        self.saved = time.monotonic()

    def add(self, name, tally, failed=None):
        for c in tally.found:
            if c["key"] in self.judged:
                continue
            if any(is_about(c, reference) for reference in self.found[name]):
                self.judged[c["key"]] = "already found"  # no need to spend tokens on it
            else:
                self.waiting.setdefault(c["key"], c)
        counts = {k: getattr(tally, k) for k in ("html", "pdf", "known", "error", "left")}
        self.reports[name] = {"council": name, **counts, "found": len(tally.found)}
        if failed:
            self.reports[name]["failed"] = failed

    def save(self, at_least_every=0):
        if time.monotonic() - self.saved < at_least_every:
            return
        dump(DATA / "candidates.json", list(self.waiting.values()))
        dump(DATA / "scan_report.json", sorted(self.reports.values(), key=lambda r: r["council"]))
        dump(DATA / "judged.json", self.judged, indent=0)
        dump(DATA / "state.json", self.state, indent=0)
        self.saved = time.monotonic()


def past_year(today=None):
    """What a file covering the past 12 months has in its name: this year, and as much of last year as still counts."""
    today = today or date.today()
    last = str(today.year - 1)
    return [str(today.year), f"{last}-12" if today.month == 12 else last]


def arguments():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--agencies", action="store_true", help="water utilities, ports and others, not councils")
    p.add_argument("--unread", action="store_true", help="only those never scanned")
    p.add_argument("--again", action="store_true", help="only those whose last scan was thin")
    p.add_argument("--only", help="part of a council's name")
    p.add_argument("--state", help="WA, NSW, QLD and so on")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--pages", type=int, default=Plan.pages)
    p.add_argument("--pdfs", type=int, default=Plan.pdfs)
    p.add_argument("--seconds", type=int, default=Plan.seconds, help="longest time on one site")
    p.add_argument("--years", default=",".join(past_year()), help="years or months to look for")
    p.add_argument("--at-once", type=int, default=16, help="sites read side by side")
    p.add_argument("--verbose", action="store_true", help="print a line for every site")
    return p.parse_args()


async def main():
    args, memory, totals = arguments(), Memory(), Counter()
    plan = Plan(args.years.split(","), args.pages, args.pdfs, args.seconds, args.agencies)
    councils, gate = choose(args, memory.reports), asyncio.Semaphore(args.at_once)

    async with async_client() as client:

        async def one(council):
            name, tally = council["name"], Tally()
            async with gate:
                try:
                    work = scan(council, client, memory.state, plan, tally)
                    await asyncio.wait_for(work, plan.seconds + 120)
                    failed = None
                except Exception as e:  # one broken site must not stop the other hundreds
                    failed = type(e).__name__
            # Kept even after a failure, because the files it read won't be opened again.
            memory.add(name, tally, failed)
            totals.update(pages=tally.html, pdfs=tally.pdf, known=tally.known, passages=len(tally.found))
            if failed:
                print(name, "stopped early:", failed, flush=True)
            elif args.verbose:
                print(memory.reports[name], flush=True)
            memory.save(at_least_every=10)

        await asyncio.gather(*map(one, councils))
    memory.save()
    print(f"{len(councils)} sites read:", dict(totals), "| waiting to be judged:", len(memory.waiting))


if __name__ == "__main__":
    asyncio.run(main())
