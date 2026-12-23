"""Polite page and PDF reader: obeys robots.txt, one request at a time per council, skips unchanged files."""
import asyncio, hashlib, json, re, subprocess, urllib.robotparser as rp
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit
import httpx
from bs4 import BeautifulSoup

UA = "UnbidTendersBot/0.1 (reads public council tender records once a week)"
MAX_BYTES = 45_000_000

def no_ai_input(robots):
    """True when a site's robots.txt sets the content signal ai-input=no. Passages end up in front of a model, so that means stay out."""
    return any(re.match(r"\s*content-signal\s*:.*\bai-input\s*=\s*no\b", line, re.I) for line in robots.splitlines())

class Site:
    """One council website."""
    def __init__(self, client, home, state, pause=0.3):
        self.c, self.home, self.state, self.pause = client, home, state, pause
        self.host, self.robots, self.requests = urlsplit(home).netloc.removeprefix("www."), {}, 0

    def same_site(self, url):
        """The council's own site, its subdomains, or the InfoCouncil service many councils publish minutes on."""
        h = urlsplit(url).netloc.lower().removeprefix("www.")
        return h == self.host or h.endswith("." + self.host) or h.endswith(".infocouncil.biz")

    async def allowed(self, url):
        host = urlsplit(url).netloc
        if host not in self.robots:
            r = self.robots[host] = rp.RobotFileParser()
            try:
                got = await self.c.get(f"https://{host}/robots.txt")
                r.parse(got.text.splitlines() if got.status_code == 200 else [])
                r.no_ai = got.status_code == 200 and no_ai_input(got.text)
            except httpx.HTTPError: r.parse([])
            self.pause = max(self.pause, min(float(r.crawl_delay(UA) or 0), 10))
        return self.robots[host].can_fetch(UA, url) and not getattr(self.robots[host], "no_ai", False)

    async def get(self, url):
        """Return (kind, body, changed). kind is html, pdf, same, skip or error."""
        if not await self.allowed(url): return "skip", "robots.txt", False
        old, head = self.state.get(url, {}), {}
        # Web pages are always re-read, because an unchanged page can still link to a changed register.
        old_head = old if old.get("pdf") else {}
        if old_head.get("etag"): head["If-None-Match"] = old_head["etag"]
        if old_head.get("modified"): head["If-Modified-Since"] = old_head["modified"]
        await asyncio.sleep(self.pause); self.requests += 1
        try:
            async with self.c.stream("GET", url, headers=head) as r:
                if r.status_code == 304: return "same", None, False
                if r.status_code != 200: return "error", str(r.status_code), False
                # A council's own file link may redirect to wherever its web host stores files. Pages may not.
                if not self.same_site(str(r.url)) and not (".pdf" in url.lower() and "pdf" in r.headers.get("content-type", "") and await self.allowed(str(r.url))):
                    return "skip", "off-site", False
                body = bytearray()
                async for part in r.aiter_bytes():
                    body += part
                    if len(body) > MAX_BYTES: return "skip", "too big", False
                body, ctype, h, enc = bytes(body), r.headers.get("content-type", ""), r.headers, r.encoding or "utf-8"
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            return "error", type(e).__name__, False
        sha = hashlib.sha1(body).hexdigest()[:16]
        changed = sha != old.get("sha")
        self.state[url] = {k: v for k, v in {"sha": sha, "etag": h.get("etag"), "modified": h.get("last-modified"), "pdf": body[:5] == b"%PDF-"}.items() if v}
        if body[:5] == b"%PDF-": return "pdf", body, changed
        if "html" in ctype: return "html", body.decode(enc, "replace"), changed
        if "json" in ctype and "documentrenderer" in url:      # OpenCities sends each meeting's file list as JSON
            try: return "html", json.loads(body).get("html", ""), changed
            except ValueError: pass
        return "skip", ctype, False

CPU = asyncio.Semaphore(3)

async def pdf_text(body, layout=False):
    async with CPU: return await _pdf_text(body, layout)

async def _pdf_text(body, layout):
    p = await asyncio.create_subprocess_exec("pdftotext", *(["-layout"] if layout else []), "-q", "-", "-", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try: out, _ = await asyncio.wait_for(p.communicate(body), 90)
    except asyncio.TimeoutError: p.kill(); return ""
    return out.decode("utf-8", "replace")

def parse_html(html):
    """Return (visible text, [(href, link text)])."""
    s = BeautifulSoup(html, "lxml")
    for t in s(["script", "style", "noscript", "svg"]): t.decompose()
    links = [(a["href"], a.get_text(" ", strip=True)) for a in s.find_all("a", href=True)]
    links += [(f["src"], "council meetings minutes") for f in s.find_all("iframe", src=True) if ".infocouncil.biz" in f["src"]]
    for t in s(["nav", "header", "footer"]): t.decompose()
    return re.sub(r"[ \t]+", " ", s.get_text(" ")), links

def opencities_meetings(html, url, years):
    """Many councils load minutes on click. Return the public address of each past meeting's file list, and the next list pages."""
    out, today = [], date.today()
    found = re.findall(r'data-cvid="([0-9a-f-]{36})"[^>]*>(.{0,900})', html, re.S)
    for cvid, near in found:
        m = re.search(r"(\d{1,2})\s+([A-Z][a-z]{2})[a-z]*\s+(20\d\d)", re.sub(r"<[^>]+>|\s+", " ", near))
        if not m: continue
        try: d = datetime.strptime(" ".join(m.groups()), "%d %b %Y").date()
        except ValueError: continue
        if d <= today and any(d.isoformat().startswith(y) for y in years):
            out.append((urljoin(url, f"/OCServiceHandler.axd?url=ocsvc/Public/meetings/documentrenderer&keywords=&cvid={cvid}"), "council meeting minutes list"))
    if out and "pageindex" not in url:
        out += [(f"{url.split('?')[0]}?dlv_OC%20CL%20Public%20Meetings=(pageindex={n})", "council meetings minutes past list") for n in (2, 3, 4)]
    return out
