"""Polite, bounded web reading.

Obeys robots.txt, crawl delays and "no AI input" signals, sends one request at a time per site, checks every
redirect before following it, and caps the size of everything it downloads.
"""

import asyncio
import hashlib
import json
import re
import resource
import subprocess
import time
import urllib.robotparser
from datetime import date, datetime
from shutil import which
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from .common import USER_AGENT
from .safety import belongs_to, host_of, is_public_https, is_safe

MAX_FILE, MAX_PAGE, MAX_ROBOTS = 45_000_000, 12_000_000, 500_000
MAX_REDIRECTS = 5
MAX_PDF_PAGES = 1500
HEADERS = {"User-Agent": USER_AGENT}


class Blocked(Exception):
    """The address isn't one we may open."""


def async_client():
    return httpx.AsyncClient(timeout=40, follow_redirects=False)


def url_key(url):
    """Short fingerprint of an address. The scan memory stores these, not the addresses themselves."""
    return hashlib.sha256(url.encode()).hexdigest()[:20]


def no_ai_input(robots):
    """True when robots.txt sets the content signal ai-input=no. Passages end up in front of a model, so stay out."""
    pattern = re.compile(r"\s*content-signal\s*:.*\bai-input\s*=\s*no\b", re.I)
    return any(pattern.match(line) for line in robots.splitlines())


class Rules:
    """One host's robots.txt."""

    def __init__(self, status, text):
        self.parser = urllib.robotparser.RobotFileParser()
        self.closed = status >= 500 or no_ai_input(text)  # a broken robots.txt means stay out (RFC 9309)
        self.parser.parse(text.splitlines() if status == 200 else [])
        self.delay = min(float(self.parser.crawl_delay(USER_AGENT) or 0), 10)

    def allow(self, url):
        return not self.closed and self.parser.can_fetch(USER_AGENT, url)


def next_hop(response):
    """Where a redirect points, always over https."""
    return urljoin(str(response.url), response.headers["location"]).replace("http://", "https://", 1)


class Site:
    """One council or agency website, read asynchronously."""

    def __init__(self, client, home, state, pause=0.3):
        self.client, self.home, self.state, self.pause = client, home, state, pause
        self.host = host_of(home).removeprefix("www.")
        self.robots = {}

    def same_site(self, url):
        """The council's own site, its subdomains, or the InfoCouncil service many councils publish minutes on."""
        return belongs_to(url, self.host) or host_of(url).endswith(".infocouncil.biz")

    async def _open(self, url, headers, limit, permitted):
        """GET with every hop checked before it is requested. Returns (response, body)."""
        for hop in range(MAX_REDIRECTS + 1):
            if not await asyncio.to_thread(is_safe, url):
                raise Blocked("unsafe address")
            if hop and not await permitted(url):
                raise Blocked("off-site")
            async with self.client.stream("GET", url, headers=headers, follow_redirects=False) as r:
                if r.has_redirect_location:
                    url = next_hop(r)
                    continue
                body = bytearray()
                if r.status_code == 200:
                    async for part in r.aiter_bytes():
                        body += part
                        if len(body) > limit:
                            raise Blocked("too big")
                return r, bytes(body)
        raise Blocked("too many redirects")

    async def allowed(self, url):
        host = host_of(url)
        if host not in self.robots:

            async def anywhere_public(_):
                return True

            try:
                r, body = await self._open(f"https://{host}/robots.txt", HEADERS, MAX_ROBOTS, anywhere_public)
                rules = Rules(r.status_code, body.decode("utf-8", "replace"))
            except (httpx.HTTPError, httpx.InvalidURL, Blocked):
                rules = Rules(503, "")  # couldn't be read, so stay out
            self.robots[host] = rules
            self.pause = max(self.pause, rules.delay)
        return self.robots[host].allow(url)

    async def get(self, url):
        """Return (kind, body, changed). kind is html, pdf, same, skip or error."""
        if not is_public_https(url):
            return "skip", "unsafe address", False
        if not await self.allowed(url):
            return "skip", "robots.txt", False
        old, headers = self.state.get(url_key(url), {}), dict(HEADERS)
        # Only files are remembered. A web page is always re-read, as it may link to something new.
        if old.get("etag"):
            headers["If-None-Match"] = old["etag"]
        if old.get("modified"):
            headers["If-Modified-Since"] = old["modified"]

        async def permitted(target):
            # A council's file link may lead to wherever its web host stores files. Its pages may not leave the site.
            return (self.same_site(target) or ".pdf" in url.lower()) and await self.allowed(target)

        await asyncio.sleep(self.pause)
        try:
            r, body = await self._open(url, headers, MAX_FILE, permitted)
        except Blocked as e:
            return "skip", str(e), False
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            return "error", type(e).__name__, False
        if r.status_code == 304:
            return "same", None, False
        if r.status_code != 200:
            return "error", str(r.status_code), False
        is_pdf = body.startswith(b"%PDF-")
        if not is_pdf and not self.same_site(str(r.url)):
            return "skip", "off-site", False
        if is_pdf:
            sha = hashlib.sha256(body).hexdigest()[:16]
            memory = {"sha": sha, "etag": r.headers.get("etag"), "modified": r.headers.get("last-modified")}
            self.state[url_key(url)] = {k: v for k, v in memory.items() if v}
            return "pdf", body, sha != old.get("sha")
        kind = r.headers.get("content-type", "")
        if len(body) > MAX_PAGE:
            return "skip", "too big", False
        if "html" in kind:
            return "html", body.decode(r.encoding or "utf-8", "replace"), True
        if "json" in kind and "documentrenderer" in url:  # OpenCities sends each meeting's file list as JSON
            try:
                return "html", str(json.loads(body).get("html", "")), True
            except (ValueError, AttributeError):
                pass
        return "skip", kind, False


class Portal:
    """One state tender portal, read synchronously. Requests can never leave its host."""

    def __init__(self, base, pause=0.4):
        self.base, self.host, self.pause = base, host_of(base), pause
        self.client = httpx.Client(headers=HEADERS, timeout=90, follow_redirects=False)
        status, text = self._send("GET", f"https://{self.host}/robots.txt", MAX_ROBOTS)
        self.rules = Rules(status, text)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.client.close()

    def _send(self, method, url, limit, **kwargs):
        for _ in range(MAX_REDIRECTS + 1):
            if host_of(url) != self.host or not is_safe(url):
                raise Blocked(f"{self.host} led somewhere else")
            with self.client.stream(method, url, **kwargs) as r:
                if r.has_redirect_location:
                    method, url, kwargs = "GET", next_hop(r), {}
                    continue
                body = bytearray()
                for part in r.iter_bytes():
                    body += part
                    if len(body) > limit:
                        raise Blocked("too big")
                return r.status_code, bytes(body).decode(r.encoding or "utf-8", "replace")
        raise Blocked("too many redirects")

    def read(self, path, method="GET", **kwargs):
        """The page's HTML. Raises if it is refused, so a broken source can't pass for an empty one."""
        url = urljoin(self.base, path)
        if not self.rules.allow(url):
            raise Blocked(f"robots.txt closes {urlsplit(url).path}")
        time.sleep(max(self.pause, self.rules.delay))
        status, text = self._send(method, url, MAX_PAGE, **kwargs)
        if status != 200:
            raise RuntimeError(f"{self.host} answered {status} for {urlsplit(url).path}")
        return text


PDF_SLOTS = asyncio.Semaphore(3)


def _limits():
    """PDFs come from strangers, so the reader gets little memory, little time, and can't write files."""
    resource.setrlimit(resource.RLIMIT_AS, (2_000_000_000, 2_000_000_000))
    resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


async def pdf_text(body, layout=False):
    """Text of a PDF, with a form feed between pages. Empty if it can't be read."""
    tool = which("pdftotext")
    if not tool:
        raise RuntimeError("pdftotext is missing. Install poppler-utils.")
    options = ["-layout"] if layout else []
    async with PDF_SLOTS:
        p = await asyncio.create_subprocess_exec(
            tool, *options, "-q", "-l", str(MAX_PDF_PAGES), "-", "-",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, preexec_fn=_limits,
        )  # fmt: skip
        try:
            out, _ = await asyncio.wait_for(p.communicate(body), 90)
        except TimeoutError:
            p.kill()
            await p.wait()
            return ""
    return out.decode("utf-8", "replace")


def parse_html(html):
    """Return (visible text, [(href, link text)])."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    links = [(a["href"], a.get_text(" ", strip=True)) for a in soup.find_all("a", href=True)]
    links += [
        (f["src"], "council meetings minutes")
        for f in soup.find_all("iframe", src=True)
        if host_of(f["src"]).endswith(".infocouncil.biz")
    ]
    for tag in soup(["nav", "header", "footer"]):
        tag.decompose()
    return re.sub(r"[ \t]+", " ", soup.get_text(" ")), links


def opencities_meetings(html, url, years):
    """Many councils load minutes on click. Return the address of each past meeting's file list, and the next list pages."""
    out, today = [], date.today()
    for cvid, near in re.findall(r'data-cvid="([0-9a-f-]{36})"[^>]*>(.{0,900})', html, re.S):
        m = re.search(r"(\d{1,2})\s+([A-Z][a-z]{2})[a-z]*\s+(20\d\d)", re.sub(r"<[^>]+>|\s+", " ", near))
        if not m:
            continue
        try:
            day = datetime.strptime(" ".join(m.groups()), "%d %b %Y").date()
        except ValueError:
            continue
        if day <= today and any(day.isoformat().startswith(y) for y in years):
            path = f"/OCServiceHandler.axd?url=ocsvc/Public/meetings/documentrenderer&keywords=&cvid={cvid}"
            out.append((urljoin(url, path), "council meeting minutes list"))
    if out and "pageindex" not in url:
        listing = f"{url.split('?')[0]}?dlv_OC%20CL%20Public%20Meetings="
        out += [(f"{listing}(pageindex={n})", "council meetings minutes past list") for n in (2, 3, 4)]
    return out
