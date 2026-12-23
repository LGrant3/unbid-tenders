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
    r = rows([base, base, {**base, "reference": "RFT 2", "check": {"now": "awarded"}}, {**base, "reference": "RFT 3", "verdict": "not_awarded"}])
    assert [x["reference"] for x in r] == ["RFT 1"]

def test_chat_verdicts_face_the_same_checks(tmp_path, monkeypatch):
    import json; from scout import handoff
    monkeypatch.setattr(handoff, "DATA", tmp_path)
    (tmp_path / "candidates.json").write_text(json.dumps([C, {**C, "key": "k2"}, {**C, "key": "k3"}]))
    good = {"verdict": "no_bids", "reference": "RFT 1", "title": "Hub", "summary": "s", "quote": "no tenders were received by the deadline"}
    v = tmp_path / "v.json"; v.write_text(json.dumps([{**good, "key": "k"}, {**good, "key": "k2", "quote": "nobody wanted this job"}, {"key": "k3", "verdict": "other"}]))
    handoff.take(v)
    assert len(list((tmp_path / "findings").glob("*.json"))) == 1
    assert [c["key"] for c in json.loads((tmp_path / "candidates.json").read_text())] == ["k2"]   # refused, so it stays in the queue
