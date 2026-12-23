from datetime import date

import pytest

from scout.common import worth_judging_from
from scout.detect import find, is_about, newest_year
from scout.scan import past_year, score, tidy

YEARS = ["2026", "2025-12"]


def kinds(text):
    return [c["kind"] for c in find(text, since=2025)]


# Real wording from council records.
@pytest.mark.parametrize(
    "text",
    [
        "RFT04 25-26 tenders were publicly advertised 10 January 2026; however, no tenders were received by the closing date.",
        "RFT 22-2025/26 Martumili Art Supplies closed 26 May 2026. No Offers were Received.",
        "At the close of the tender period in 2026 Council did not receive any submissions for the contract.",
        "RFT CON00819 Disposal of Biosolids. Open request for tender closed on 28 October 2026 at 10am with no responses received.",
    ],
)
def test_no_bids(text):
    assert kinds(text) == ["no_bids"]


def test_not_awarded():
    assert kinds("RFT 24-2025/26 Unsealed Roads. All Tenders were Rejected 18/4/2026") == ["not_awarded"]


@pytest.mark.parametrize(
    "text",
    [
        # Planning, not buying
        "The development application was advertised to adjoining owners by the contractor in 2026. No submissions were received.",
        # Policy wording
        "Procurement policy 2026: where no tenders were received the CEO may negotiate with a contractor.",
        # Regulation wording
        "Tenders 2026: publicly invited tenders for the supply of the goods but no tender was submitted that met the tender specifications.",
        # Too old
        "RFT 07/007 closed 6 December 2007. No tenders received.",
        # The opposite: there were bids, just no late ones
        "The tender closed on 5 August 2026. Eight (8) submissions were received and no late tenders were received. The tender evaluation panel met.",
        "RFT 9-2026 for the pool contract. The price preference was not applied as no submissions were received from local tenderers.",
        "Request for tender 12-2026. Council does not accept submissions via email. Tenders are lodged on Tenderlink.",
        "Tender opening report for RFT 115-25. Tenders closed 2026. Late Tenders Received: Nil. The opening of the tender was witnessed.",
    ],
)
def test_false_alarms_are_ignored(text):
    assert kinds(text) == []


def test_years():
    assert newest_year("25/26 program, 2024") == 2026
    assert newest_year("none") is None
    assert newest_year("closed 26/5/26") == newest_year("29 Jul 26") == 2026
    assert newest_year("21 Feb 24") == 2024
    assert past_year(date(2026, 12, 23)) == ["2026", "2025-12"]
    assert past_year(date(2027, 1, 5)) == ["2027", "2026"]


def test_tokens_are_not_spent_on_tenders_about_to_drop_off():
    assert worth_judging_from(date(2026, 12, 23)) == 2026
    assert worth_judging_from(date(2027, 3, 1)) == 2026


def test_hidden_characters_are_removed():
    text = "RFT 1 closed 1 May 2026. No ten\u200bders were \x1b\u202ereceived for the contract."
    assert find(text, since=2025)[0]["phrase"] == "No tenders were received"


def test_known_tenders_are_recognised_when_a_register_shifts():
    row = (
        "RFT 0000067 Shakespeare Park 29 Jul 26 NO TENDERS RECEIVED RFT 0000081 Lot 481 20 Jul 26 No Problems"
    )
    passage = {"snippet": row, "phrase": "NO TENDERS RECEIVED"}
    assert is_about(passage, "RFT 0000067")
    assert not is_about(passage, "RFT 0000081")  # the next row
    assert not is_about({**passage, "snippet": f"RFT 0000043 Seating {row}"}, "RFT 0000043")  # the row before
    assert not is_about(passage, "67")  # too short to be sure


def test_link_choice():
    assert score("https://x/tender-register", "", YEARS) == 0
    assert score("https://x/documents/1/minutes-march-2023.pdf", "", YEARS) is None
    assert score("https://x/purchasing-policy.pdf", "tender", YEARS) is None


def test_links_are_tidied():
    base = "https://x.gov.au/a/"
    assert tidy(base, "b c.pdf#p") == "https://x.gov.au/a/b%20c.pdf"
    assert tidy(base, "http://x.gov.au/") == "https://x.gov.au/"
    for href in ("javascript:alert(1)", "mailto:a@x", "file:///etc/passwd", "https://[bad"):
        assert tidy(base, href) is None
