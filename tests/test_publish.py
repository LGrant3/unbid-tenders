from datetime import date

import pytest

from scout.links import find_page
from scout.publish import SITE, Refused, kind, links, rows, stamp, text

TODAY = date(2026, 12, 23)
BASE = {
    "verdict": "no_bids",
    "reference": "RFT 1",
    "title": "Hub",
    "closed": "2026-02-27",
    "decided": None,
    "summary": "s",
    "council": "Shire of X",
    "state": "WA",
    "url": "https://x.wa.gov.au/a",
    "checked": "2026-12-23",
}


def listed(*changes):
    return rows([{**BASE, **c} for c in changes], today=TODAY)


def test_gone_and_duplicates_are_hidden():
    got = listed(
        {},
        {},
        {"reference": "RFT 2", "check": {"now": "awarded"}},
        {"reference": "RFT 3", "verdict": "not_awarded", "closed": "2026-10-01"},
    )
    assert {r["reference"]: r["no_bids"] for r in got} == {"RFT 1": True, "RFT 3": False}


def test_old_tenders_drop_off():
    old = {**BASE, "closed": "2025-06-01", "decided": "2025-07-01"}
    assert rows([old], today=TODAY) == []
    assert len(rows([old], today=date(2026, 1, 5))) == 1


def test_reserved_for_named_suppliers_leaves_the_no_bids_list():
    assert listed({"check": {"now": "reserved"}})[0]["no_bids"] is False
    assert listed({"check": {"now": "unknown"}})[0]["no_bids"] is True


@pytest.mark.parametrize(
    "change",
    [
        {"url": "javascript:alert(1)"},
        {"url": "http://x.wa.gov.au/a"},
        {"url": "https://127.0.0.1/a"},
        {"url": 'https://x.wa.gov.au/"onclick='},
        {"tender_url": "data:text/html,<script>1</script>"},
        {"check": {"now": "unknown", "best_url": "https://user:pass@evil.example/"}},
        {"title": "x" * 301},
        {"title": {"html": "x"}},
        {"closed": "soon"},
        {"page": "1#"},
        {"state": "XX"},
    ],
)
def test_bad_fields_stop_the_build(change):
    with pytest.raises(Refused):
        listed(change)


def test_invisible_characters_are_removed():
    assert text("Pool\u202e\u200b  upgrade\n\x00") == "Pool upgrade"


def test_links_say_what_they_open():
    papers = "https://x.nsw.gov.au/agendas-and-minutes/27-october-2026-ordinary-council-meeting-business-paper_1.pdf"
    assert kind(papers) == "papers"
    minutes = "https://y.infocouncil.biz/RedirectToDoc.aspx?URL=Open/2026/08/OC_19082026_MIN_1212.PDF"
    assert kind(minutes) == "minutes"
    assert kind("https://w.wa.gov.au/ClientData/Electronic_RFx_Register_2025.pdf") == "register"
    assert kind("https://www.tenders.vic.gov.au/tender/view?id=1") == "tender"
    assert links({"page": 9, "tender_url": "https://t.gov.au"}, "https://c.gov.au/minutes.pdf") == {
        "url": "https://t.gov.au",
        "link": "View tender",
        "page": 9,
        "source": "https://c.gov.au/minutes.pdf#page=9",
        "source_link": "View council minutes",
    }


def test_the_right_page_is_found():
    pages = ["No tenders were received for the pool", "RFT 12-26 hub. No tenders were", "received for it"]
    assert find_page(pages, "no tenders were received", "Evacuation hub", "RFT 12-26") == 2
    assert find_page(pages, "something else entirely", "Evacuation hub", "RFT 12-26") is None


def test_changed_files_get_new_addresses(tmp_path):
    (tmp_path / "style.css").write_text("a")
    (tmp_path / "app.js").write_text("a")
    page = '<link href="style.css"><script src="app.js?v=old"></script>'
    before = stamp(page, tmp_path)
    assert stamp(before, tmp_path) == before
    (tmp_path / "style.css").write_text("b")
    after = stamp(before, tmp_path)
    assert after != before
    assert after.count("?v=") == 2


def test_the_page_is_stamped():
    page = (SITE / "index.html").read_text(encoding="utf-8")
    assert stamp(page) == page
