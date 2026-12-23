import json

import pytest

from scout import portals
from scout.lists import vic_rows
from scout.nt import NONE, closing_list
from scout.portals import save, similar, soup_of
from scout.qbuild import cancelled, failed, no_offers


def test_reissued_tenders_are_caught():
    assert similar(
        "SARINA STATE HIGH SCHOOL - Principal Consultant - Consultancy Lift plus other upgrades",
        "SARINA STATE HIGH SCHOOL - Principal Consultant - EFA Stage 2 works",
    )
    assert not similar(
        "BUNDABERG COURTHOUSE - Fee Proposal - Principal Mechanical Design - HVAC further works",
        "INNISFAIL COURTHOUSE - Principal Consultancy - Principal Consultant",
    )


def test_a_match_someone_ruled_out_stays_ruled_out(tmp_path, monkeypatch):
    monkeypatch.setattr(portals, "DATA", tmp_path)
    (tmp_path / "findings").mkdir()
    cleared = {"check": {"now": "unknown", "cleared": ["Current 9 LIFT -  - Works"]}}
    (tmp_path / "findings" / "qld-x-1.json").write_text(json.dumps(cleared))
    known = {"state": "QLD", "buyer": "X", "number": "1", "title": "Lift", "closed": None}
    known |= {"summary": "s", "quote": "q", "url": "https://x.gov.au/", "verdict": "no_bids"}
    assert save(**known, match="Current 9 LIFT - - Works") == "unknown"
    assert save(**known, match="Accepted 9 LIFT - - Works") == "review"  # the status moved on


def test_a_possible_match_waits_for_a_person(tmp_path, monkeypatch):
    monkeypatch.setattr(portals, "DATA", tmp_path)
    tender = {
        "state": "NT",
        "buyer": "NT Government, Barkly",
        "number": "T1",
        "title": "Tanks",
        "closed": "2026-09-01",
        "summary": "s",
        "quote": NONE,
        "url": "https://tendersonline.nt.gov.au/Tender/Details/1",
        "verdict": "no_bids",
    }
    assert save(**tender) == "unknown"
    assert save(**tender, match="Current T1A Tanks") == "review"
    assert save(**tender) == "review"  # stays held back until someone clears it
    with pytest.raises(ValueError):
        save(**{**tender, "url": "javascript:alert(1)"})


@pytest.mark.parametrize(
    "reason",
    [
        "No offers received",
        "Cancelled due to nil offers, to be retendered.",
        "Tender cancelled due to receiving no offers.",
    ],
)
def test_qbuild_no_offers(reason):
    assert no_offers(reason)


@pytest.mark.parametrize(
    ("reason", "listed"),
    [
        ("all suppliers withdrew offers", True),
        ("submissions received lack of value for money", True),
        ("No conforming offers received", False),
        ("Tender cancelled due to age", False),
        ("Tender Withdrawn", False),
        ("Change in scope", False),
    ],
)
def test_qbuild_offers_that_failed(reason, listed):
    assert not no_offers(reason)
    assert bool(failed(reason)) is listed


def test_qbuild_cancelled_row():
    link = '<a href="TenderDetailsCancelled.aspx?tid=7">{}</a>'
    page = f"""<table id="x_gvTenders"><tr><td>{link.format("967")}</td><td><table><tr><td>{link.format("Lift")}</td></tr></table>
    Reason: No offers received. Date: 2/09/2026</td></tr></table>"""
    assert cancelled(soup_of(page)) == {
        "7": {"number": "967", "title": "Lift", "reason": "No offers received.", "cancelled": "2026-09-02"}
    }


def test_nt_closing_list():
    page = (
        "Closing list Index T26-1306 Repairs of Systems Q26-0100 Fencing Works Details T26-1306 Repairs of Systems "
        "Tenderers No Tenders Received Q26-0100 Fencing Works Tenderers Acme Pty Ltd Back to list"
    )
    assert [(n, t, b.startswith(NONE)) for n, t, b in closing_list(page)] == [
        ("T26-1306", "Repairs of Systems", True),
        ("Q26-0100", "Fencing Works", False),
    ]


def test_victorian_list_row():
    page = """<table><tr data-tender-code="RFT 9"><td class="tender-code-state"><b>RFT 9</b><br>
    <span class="tender-row-state">Not Awarded</span><br>Request for Tender</td>
    <td><a href="/tender/view?id=77" class="strong tenderRowTitle"> Tanks </a>
    <span class="line-item-detail">Issued by: Some Water</span></td>
    <td><span class="closing_date">Tue, 29 September 2026 2:00 pm</span></td></tr></table>"""
    assert vic_rows(page) == [
        {
            "number": "RFT 9",
            "title": "Tanks",
            "buyer": "Some Water",
            "kind": "Request for Tender",
            "status": "Not Awarded",
            "id": 77,
            "closed": "2026-09-29",
        }
    ]
