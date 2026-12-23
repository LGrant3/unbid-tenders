"""The scanner reads hostile territory. These tests cover what a malicious page could try."""

import asyncio
import json
import shutil

import httpx
import pytest

from scout import fetch, safety
from scout.fetch import Blocked, Portal, Rules, Site, no_ai_input, opencities_meetings, parse_html, pdf_text
from scout.scan import Plan, Tally, scan, score

HOME = "https://www.x.wa.gov.au/"


@pytest.mark.parametrize(
    "url",
    [
        "http://x.gov.au/",
        "file:///etc/passwd",
        "https://localhost/",
        "https://127.0.0.1/",
        "https://127.1/",
        "https://2130706433/",
        "https://0x7f.1/",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/",
        "https://10.0.0.5/",
        "https://printer.local/",
        "https://metadata.google.internal/",
        "https://user:pass@x.gov.au/",
        "https://x.gov.au:8443/",
        "https://x.gov.au:port/",
        "https://x.gov.au\t.evil.example/",
        "https://x.gov.au\x00/",
        "https://x.gov.au%2eevil.example/",
        "https://x.gov.au\\@evil.example/",
        "https://\u2179.gov.au/",
        "https://x..gov.au/",
        "",
    ],
)
def test_unsafe_addresses_are_refused(url):
    assert not safety.is_public_https(url)


def test_ordinary_addresses_are_allowed():
    assert safety.is_public_https("https://www.x.wa.gov.au/a?b=c#page=2")


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "169.254.169.254", "::1", "fd00::1"])
def test_public_names_with_private_addresses_are_refused(monkeypatch, ip):
    monkeypatch.setattr(safety.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (ip, 443))])
    safety.resolves_publicly.cache_clear()
    assert not safety.is_safe("https://sneaky.example/")
    safety.resolves_publicly.cache_clear()


def test_lookalike_hosts_are_off_site():
    site = Site(None, HOME, {})
    assert site.same_site("https://docs.x.wa.gov.au/a")
    assert site.same_site("https://shire.infocouncil.biz/")
    for url in (
        "https://x.wa.gov.au.evil.example/",
        "https://evilx.wa.gov.au/",
        "https://evil-infocouncil.biz/",
    ):
        assert not site.same_site(url)


def read(url, handler, state=None):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await Site(client, HOME, {} if state is None else state, pause=0).get(url)

    return asyncio.run(go())


def server(pages, asked=None):
    def handler(request):
        if asked is not None:
            asked.append(str(request.url))
        return pages.get(str(request.url), httpx.Response(404))

    return handler


def html(text):
    return httpx.Response(200, html=text)


@pytest.mark.parametrize(
    "target",
    ["https://127.0.0.1/admin", "https://169.254.169.254/", "https://evil.example/", "file:///etc/passwd"],
)
def test_redirects_are_checked_before_they_are_followed(target):
    asked = []
    pages = {
        HOME + "a": httpx.Response(302, headers={"location": target}),
        "https://evil.example/": html("hi"),
    }
    assert read(HOME + "a", server(pages, asked))[0] == "skip"
    assert not any(url.startswith(target) for url in asked)


def test_redirects_within_the_site_are_followed_over_https():
    moved = httpx.Response(301, headers={"location": "http://www.x.wa.gov.au/b"})
    assert read(HOME + "a", server({HOME + "a": moved, HOME + "b": html("hello")}))[1] == "hello"


def test_redirect_loops_stop():
    loop = httpx.Response(302, headers={"location": HOME + "a"})
    assert read(HOME + "a", server({HOME + "a": loop}))[:2] == ("skip", "too many redirects")


def test_oversized_files_are_dropped(monkeypatch):
    monkeypatch.setattr(fetch, "MAX_FILE", 1000)
    assert read(HOME + "a", server({HOME + "a": html("x" * 5000)}))[:2] == ("skip", "too big")


def test_robots_txt_is_obeyed():
    robots = httpx.Response(200, text="User-agent: *\nDisallow: /private")
    pages = {HOME + "robots.txt": robots, HOME + "private/a": html("no"), HOME + "b": html("yes")}
    assert read(HOME + "private/a", server(pages))[:2] == ("skip", "robots.txt")
    assert read(HOME + "b", server(pages))[1] == "yes"


def test_a_broken_robots_txt_means_stay_out():
    assert not Rules(503, "").allow(HOME)
    assert Rules(404, "").allow(HOME)


def test_an_unreadable_robots_txt_means_stay_out():
    def handler(request):
        if request.url.path == "/robots.txt":
            raise httpx.ConnectTimeout("no answer")
        return html("hello")

    assert read(HOME + "a", handler)[:2] == ("skip", "robots.txt")


def test_passages_survive_a_site_that_stops_answering():
    text = "RFT 9 closed 1 October 2026. No tenders were received for the contract."

    async def handler(request):
        if request.url.path == "/slow-tender":
            await asyncio.sleep(60)
        if request.url.path == "/":
            return html('<a href="/past-tenders">past tenders</a><a href="/slow-tender">tender</a>')
        return html(text) if request.url.path == "/past-tenders" else httpx.Response(404)

    async def go():
        tally, plan = Tally(), Plan(["2026"], seconds=60)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            council = {"name": "X", "state": "WA", "home": HOME}
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(scan(council, client, {}, plan, tally), 4)
        return tally

    assert [p["phrase"] for p in asyncio.run(go()).found] == ["No tenders were received"]


def test_ai_input_signal_is_obeyed():
    assert no_ai_input("User-agent: *\nContent-Signal: search=yes, ai-input=no, ai-train=no\nAllow: /")
    assert not no_ai_input("# ai-input: putting content into AI models\nUser-agent: *\nAllow: /")
    assert not no_ai_input("User-agent: *\nContent-Signal: search=yes,ai-train=no\nAllow: /")


def test_files_are_remembered_and_addresses_are_not():
    state = {}
    pdf = httpx.Response(200, content=b"%PDF-1.7 x", headers={"etag": '"1"'})
    assert read(HOME + "a.pdf", server({HOME + "a.pdf": pdf}), state)[0::2] == ("pdf", True)
    assert len(state) == 1
    assert "gov.au" not in json.dumps(state)


def test_portals_never_leave_their_host(monkeypatch):
    def handler(request):
        if request.url.path == "/away":
            return httpx.Response(302, headers={"location": "https://evil.example/"})
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /closed")
        return httpx.Response(200, text="ok") if request.url.host == "portal.gov.au" else html("evil")

    client = httpx.Client
    monkeypatch.setattr(
        fetch.httpx, "Client", lambda **k: client(**k, transport=httpx.MockTransport(handler))
    )
    with Portal("https://portal.gov.au", pause=0) as portal:
        assert portal.read("/fine") == "ok"
        for path in ("/away", "/closed", "https://evil.example/", "//evil.example/"):
            with pytest.raises(Blocked):
                portal.read(path)


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="needs poppler-utils")
def test_a_broken_pdf_is_just_empty():
    assert asyncio.run(pdf_text(b"%PDF-1.7 not really a pdf")).strip() == ""


def test_dynamic_minutes_lists():
    row = '<a data-cvid="0d199466-ea1c-4499-bb42-a16907310d09" href="#"><span>{}</span></a>'
    page = "https://www.x.vic.gov.au/minutes"
    url, label = opencities_meetings(row.format("1 January 2026"), page, ["2026"])[0]
    assert "cvid=0d199466" in url
    assert score(url, label, ["2026"]) == 2
    assert not opencities_meetings(row.format("1 January 2019"), page, ["2026"])


def test_infocouncil_frame_is_followed():
    frames = '<iframe src="https://yass.infocouncil.biz/"></iframe><iframe src="https://www.youtube.com/x"></iframe>'
    assert [href for href, _ in parse_html(frames)[1]] == ["https://yass.infocouncil.biz/"]
