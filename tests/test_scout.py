from datetime import date
import types
from scout.detect import find, newest_year
from scout.investigate import Browser
from scout.judge import Finding, Meter, judge, marked, problems
from scout.publish import rows
from scout.scan import score

Y = ["2026", "2025-12"]
def kinds(t): return [c["kind"] for c in find(t)]

# Real wording from council records.
def test_no_bids(): 
    for t in ["RFT04 25-26 tenders were publicly advertised 10 January 2026; however, no tenders were received by the closing date.",
              "RFT 22-2025/26 Martumili Art Supplies closed 26 May 2026. No Offers were Received.",
              "At the close of the tender period in 2026 Council did not receive any submissions for the contract."]:
        assert kinds(t) == ["no_bids"], t
def test_not_awarded():
    assert kinds("RFT 24-2025/26 Unsealed Roads. All Tenders were Rejected 18/4/2026") == ["not_awarded"]
def test_planning_is_ignored():
    assert not find("The development application was advertised to adjoining owners by the contractor in 2026. No submissions were received.")
def test_policy_wording_is_ignored():
    assert not find("Procurement policy 2026: where no tenders were received the CEO may negotiate with a contractor.")
def test_regulation_wording_is_ignored():
    assert not find("Tenders 2026: publicly invited tenders for the supply of the goods but no tender was submitted that met the tender specifications.")
def test_old_records_are_ignored():
    assert not find("RFT 07/007 closed 6 December 2007. No tenders received.")
def test_years(): assert newest_year("25/26 program, 2024") == 2026 and newest_year("none") is None
def test_link_choice():
    assert score("https://x/tender-register", "", Y) == 0
    assert score("https://x/documents/1/minutes-march-2023.pdf", "", Y) is None
    assert score("https://x/purchasing-policy.pdf", "tender", Y) is None

C = {"key": "k", "council": "Shire of X", "state": "WA", "url": "https://www.x.wa.gov.au/a.pdf", "phrase": "no tenders were received", "snippet": "RFT 1 closed 27 February 2026 and no tenders were received by the deadline."}
def F(**k): return Finding(**{**dict(verdict="no_bids", reference="RFT 1", title="Hub", closed="2026-02-27", decided=None, summary="s", quote="no tenders were received by the deadline"), **k})
class Fake:
    """Stands in for the Claude API, so tests cost nothing."""
    def __init__(self, *answers): self.a, self.messages, self.models = list(answers), self, []
    def parse(self, model, **_):
        self.models.append(model)
        return types.SimpleNamespace(parsed_output=self.a.pop(0), usage=types.SimpleNamespace(input_tokens=900, output_tokens=150, cache_creation_input_tokens=0, cache_read_input_tokens=0))

def test_both_agree(): assert judge(Fake(F(), F()), Meter(), C)[0].closed == "2026-02-27"
def test_disagreement_is_refused(): assert judge(Fake(F(), F(verdict="not_awarded")), Meter(), C)[0] is None
def test_made_up_quote_is_refused(): assert "quote" in judge(Fake(F(quote="nobody bid on this at all")), Meter(), C)[1]
def test_other_costs_one_call():
    f = Fake(F(verdict="other")); judge(f, Meter(), C); assert len(f.models) == 1
def test_future_date_is_refused(): assert problems(F(closed="2099-01-01"), C)
def test_phrase_is_marked(): assert ">>>no tenders were received<<<" in marked(C)
def test_known_tender_skips_the_second_model():
    f = Fake(F()); assert judge(f, Meter(), C, {"shire-of-x-rft-1"})[1] == "already found" and len(f.models) == 1
def test_budget_stops():
    import pytest; from scout.judge import OverBudget
    m = Meter(cap=0.0)
    with pytest.raises(OverBudget): judge(Fake(F()), m, C)
def test_agent_stays_on_council_site():
    import asyncio
    b = Browser(None, "https://www.x.wa.gov.au/")
    assert asyncio.run(b.read_page("https://evil.example/", "tender")).startswith("Refused")

def test_site_hides_gone_and_duplicates():
    base = {**F().model_dump(), "council": "Shire of X", "state": "WA", "url": "https://a", "checked": "2026-12-23"}
    r = rows([base, base, {**base, "reference": "RFT 2", "check": {"now": "awarded"}}, {**base, "reference": "RFT 3", "verdict": "not_awarded", "closed": "2026-10-01"}], today=date(2026, 12, 23))
    assert {x["reference"]: x["no_bids"] for x in r} == {"RFT 1": True, "RFT 3": False}      # no-bid tenders are in both lists, the rest only in "not awarded"

def test_old_declined_tenders_drop_off():
    old = {**F().model_dump(), "council": "Shire of X", "state": "WA", "url": "https://a", "verdict": "not_awarded", "closed": "2025-06-01", "decided": "2025-07-01"}
    assert rows([old], today=date(2026, 12, 23)) == [] and len(rows([old], today=date(2026, 1, 5))) == 1
    assert rows([{**old, "verdict": "no_bids"}], today=date(2026, 12, 23)) == []

def test_chat_verdicts_face_the_same_checks(tmp_path, monkeypatch):
    import json; from scout import handoff
    monkeypatch.setattr(handoff, "DATA", tmp_path)
    (tmp_path / "candidates.json").write_text(json.dumps([C, {**C, "key": "k2"}, {**C, "key": "k3"}]))
    good = {"verdict": "no_bids", "reference": "RFT 1", "title": "Hub", "summary": "s", "quote": "no tenders were received by the deadline"}
    v = tmp_path / "v.json"; v.write_text(json.dumps([{**good, "key": "k"}, {**good, "key": "k2", "quote": "nobody wanted this job"}, {"key": "k3", "verdict": "other"}]))
    handoff.take(v)
    assert len(list((tmp_path / "findings").glob("*.json"))) == 1
    assert [c["key"] for c in json.loads((tmp_path / "candidates.json").read_text())] == ["k2"]   # refused, so it stays in the queue

def test_dynamic_minutes_lists():
    from datetime import date; from scout.fetch import opencities_meetings
    row = '<a data-cvid="0d199466-ea1c-4499-bb42-a16907310d09" href="#"><span>{}</span></a>'
    y = str(date.today().year)
    got = opencities_meetings(row.format(f"1 January {y}") , "https://www.x.vic.gov.au/minutes", [y])
    assert "cvid=0d199466" in got[0][0] and score(got[0][0], got[0][1], [y]) == 2
    assert not opencities_meetings(row.format("1 January 2019"), "https://www.x.vic.gov.au/minutes", [y])

def test_ai_input_signal_is_obeyed():
    from scout.fetch import no_ai_input
    assert no_ai_input("User-agent: *\nContent-Signal: search=yes, ai-input=no, ai-train=no\nAllow: /")
    assert not no_ai_input("# ai-input: inputting content into one or more AI models\nUser-agent: *\nAllow: /")
    assert not no_ai_input("User-agent: *\nContent-Signal: search=yes,ai-train=no\nAllow: /")

def test_infocouncil_frame_is_followed():
    from scout.fetch import parse_html
    links = parse_html('<iframe src="https://yass.infocouncil.biz/"></iframe><iframe src="https://www.youtube.com/x"></iframe>')[1]
    assert [h for h, _ in links] == ["https://yass.infocouncil.biz/"]

def test_repeat_false_alarms_are_filtered():
    from scout.detect import find
    for t in ("The tender closed on 5 August 2026. Eight (8) submissions were received and no late tenders were received. The tender evaluation panel met.",
              "Request for tender 12-2026. Council does not accept submissions via email. Tenders are lodged on Tenderlink.",
              "Tender opening report for RFT 115-25. Tenders closed 2026. Late Tenders Received: Nil. The opening of the tender was witnessed."):
        assert find(t) == [], t
    assert find("RFT CON00819 Disposal of Biosolids. Open request for tender closed on 28 October 2026 at 10am with no responses received.")

def test_reserved_for_named_suppliers_leaves_the_no_bids_list():
    from scout.publish import rows
    f = {"verdict": "no_bids", "state": "QLD", "council": "X", "title": "T", "summary": "s", "closed": "2026-08-26", "url": "https://x.qld.gov.au/a"}
    assert [r["no_bids"] for r in rows([{**f, "check": {"now": "reserved"}}])] == [False] and [r["no_bids"] for r in rows([{**f, "check": {"now": "unknown"}}])] == [True]

def test_reissued_state_tenders_are_caught():
    from scout.portals import similar
    assert similar("SARINA STATE HIGH SCHOOL - Principal Consultant - Consultancy Lift plus other upgrades", "SARINA STATE HIGH SCHOOL - Principal Consultant - EFA Stage 2 works")
    assert not similar("BUNDABERG COURTHOUSE - Fee Proposal - Principal Mechanical Design - HVAC further works", "INNISFAIL COURTHOUSE - Principal Consultancy - Principal Consultant")

def test_qbuild_reasons():
    from scout.qbuild import no_offers
    for t in ("No offers received", "Cancelled due to nil offers, to be retendered.", "Tender cancelled due to receiving no offers."): assert no_offers(t), t
    for t in ("all suppliers withdrew offers", "No conforming offers received", "Tender cancelled due to age", "submissions received lack of value for money"): assert not no_offers(t), t

def test_nt_closing_list():
    from scout.nt import closing_list, NONE
    page = "Closing list Index T26-1306 Repairs of Systems Q26-0100 Fencing Works Details T26-1306 Repairs of Systems Tenderers No Tenders Received Q26-0100 Fencing Works Tenderers Acme Pty Ltd Back to list"
    got = closing_list(page)
    assert [(n, t, b.startswith(NONE)) for n, t, b in got] == [("T26-1306", "Repairs of Systems", True), ("Q26-0100", "Fencing Works", False)]

def test_victorian_list_row():
    from scout.lists import vic_rows
    html = '''<table><tr data-tender-code="RFT 9"><td class="tender-code-state"><b>RFT 9</b><br><span class="tender-row-state">Not Awarded</span><br>Request for Tender</td>
    <td><a href="/tender/view?id=77" class="strong tenderRowTitle"> Tanks </a><span class="line-item-detail">Issued by: Some Water</span></td><td><span class="closing_date">Tue, 29 September 2026 2:00 pm</span></td></tr></table>'''
    assert vic_rows(html) == [{"number": "RFT 9", "title": "Tanks", "buyer": "Some Water", "kind": "Request for Tender", "status": "Not Awarded", "id": 77, "closed": "2026-09-29"}]

def test_qbuild_failed_offers():
    from scout.qbuild import failed
    assert failed("all suppliers withdrew offers") and failed("submissions received lack of value for money")
    assert not failed("Tender cancelled due to age") and not failed("Tender Withdrawn") and not failed("Change in scope")

def test_links_say_what_they_open():
    from scout.publish import kind, links
    assert kind("https://x.nsw.gov.au/Council/agendas-and-minutes/27-october-2026-ordinary-council-meeting-business-paper_1.pdf") == "papers"
    assert kind("https://y.infocouncil.biz/RedirectToDoc.aspx?URL=Open/2026/08/OC_19082026_MIN_1212.PDF") == "minutes"
    assert kind("https://w.wa.gov.au/ClientData/Electronic_RFx_Register_2025.pdf") == "register"
    assert kind("https://www.tenders.vic.gov.au/tender/view?id=1") == "tender"
    a = links({"page": 9, "tender_url": "https://t"}, "https://c/minutes.pdf")
    assert (a["url"], a["link"], a["source"], a["source_link"]) == ("https://t", "View tender", "https://c/minutes.pdf#page=9", "View council minutes")
