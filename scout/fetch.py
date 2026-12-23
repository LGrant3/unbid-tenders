"""Polite page and PDF reader: obeys robots.txt, one request at a time per council, skips unchanged files."""
import asyncio, hashlib, re, subprocess, urllib.robotparser as rp
from urllib.parse import urlsplit
import httpx
from bs4 import BeautifulSoup

UA = "UnbidTendersBot/0.1 (reads public council tender records once a day)"
MAX_BYTES = 45_000_000

class Site:
    """One council website."""
    def __init__(self, client, home, state, pause=0.3):
        self.c, self.home, self.state, self.pause = client, home, state, pause
        self.host, self.robots, self.requests = urlsplit(home).netloc.removeprefix("www."), None, 0

    def same_site(self, url):
        return urlsplit(url).netloc.removeprefix("www.") == self.host

    async def allowed(self, url):
        if self.robots is None:
            self.robots = rp.RobotFileParser()
            try:
                r = await self.c.get(f"https://{urlsplit(self.home).netloc}/robots.txt")
                self.robots.parse(r.text.splitlines() if r.status_code == 200 else [])
            except httpx.HTTPError:
                self.robots.parse([])
        return self.robots.can_fetch(UA, url)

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
                if not self.same_site(str(r.url)): return "skip", "off-site", False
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
    for t in s(["nav", "header", "footer"]): t.decompose()
    return re.sub(r"[ \t]+", " ", s.get_text(" ")), links
