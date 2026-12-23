import asyncio
import json
from types import SimpleNamespace

import pytest

from scout import handoff
from scout.investigate import Browser, places
from scout.judge import Finding, Meter, OverBudget, judge, marked, problems

PASSAGE = {
    "key": "k",
    "kind": "no_bids",
    "council": "Shire of X",
    "state": "WA",
    "url": "https://www.x.wa.gov.au/a.pdf",
    "phrase": "no tenders were received",
    "snippet": "RFT 1 closed 27 February 2026 and no tenders were received by the deadline.",
}
ANSWER = {
    "verdict": "no_bids",
    "reference": "RFT 1",
    "title": "Hub",
    "closed": "2026-02-27",
    "decided": None,
    "summary": "s",
    "quote": "no tenders were received by the deadline",
}


def finding(**changes):
    return Finding(**{**ANSWER, **changes})


class FakeClaude:
    """Stands in for the Claude API, so tests cost nothing."""

    def __init__(self, *answers):
        self.answers, self.messages, self.models = list(answers), self, []

    def parse(self, model, **_):
        self.models.append(model)
        usage = SimpleNamespace(
            input_tokens=900, output_tokens=150, cache_creation_input_tokens=0, cache_read_input_tokens=0
        )
        return SimpleNamespace(parsed_output=self.answers.pop(0), usage=usage)


def test_both_models_agree():
    assert judge(FakeClaude(finding(), finding()), Meter(), PASSAGE)[0].closed == "2026-02-27"


def test_disagreement_is_refused():
    claude = FakeClaude(finding(), finding(verdict="not_awarded"))
    assert judge(claude, Meter(), PASSAGE)[0] is None


def test_made_up_quote_is_refused():
    claude = FakeClaude(finding(quote="nobody bid on this at all"))
    assert "quote" in judge(claude, Meter(), PASSAGE)[1]


def test_future_date_is_refused():
    assert problems(finding(closed="2099-01-01"), PASSAGE)


def test_other_costs_one_call():
    claude = FakeClaude(finding(verdict="other"))
    judge(claude, Meter(), PASSAGE)
    assert len(claude.models) == 1


def test_known_tender_skips_the_second_model():
    claude = FakeClaude(finding())
    assert judge(claude, Meter(), PASSAGE, lambda f: True)[1] == "already found"
    assert len(claude.models) == 1


def test_budget_stops_the_run():
    with pytest.raises(OverBudget):
        judge(FakeClaude(finding()), Meter(cap=0.0), PASSAGE)


def test_phrase_is_marked():
    assert ">>>no tenders were received<<<" in marked(PASSAGE)


def test_chat_verdicts_face_the_same_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(handoff, "DATA", tmp_path)
    waiting = [{**PASSAGE, "key": key} for key in ("good", "invented", "other")]
    (tmp_path / "candidates.json").write_text(json.dumps(waiting))
    verdicts = [
        {**ANSWER, "key": "good"},
        {**ANSWER, "key": "invented", "quote": "nobody wanted this job"},
        {"key": "other", "verdict": "other"},
    ]
    (tmp_path / "verdicts.json").write_text(json.dumps(verdicts))
    handoff.take(tmp_path / "verdicts.json")
    assert [p.name for p in (tmp_path / "findings").iterdir()] == ["shire-of-x-rft-1.json"]
    left = json.loads((tmp_path / "candidates.json").read_text())
    assert [p["key"] for p in left] == ["invented"]  # refused, so it stays in the queue


def test_a_hostile_reference_cannot_choose_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(handoff, "DATA", tmp_path)
    result, _ = handoff.settle({**ANSWER, "reference": "../../.github/workflows/x"}, PASSAGE)
    assert result == "agreed"
    assert [p.name for p in tmp_path.rglob("*.json")] == ["shire-of-x-github-workflows-x.json"]


def test_agent_stays_on_the_council_site():
    browser = Browser(None, "https://www.x.wa.gov.au/")
    for url in ("https://evil.example/", "//evil.example/", "https://x.wa.gov.au.evil.example/"):
        assert asyncio.run(browser.read_page(url, "tender")).startswith("Refused")


def test_agent_cannot_claim_what_it_has_not_seen():
    browser = Browser(None, "https://www.x.wa.gov.au/")
    page = "https://www.x.wa.gov.au/tenders"
    browser.pages[page] = ("RFT 1 was awarded to Acme Pty Ltd in June", [])
    seen = {"now": "awarded", "evidence": "awarded to Acme", "evidence_url": page, "best_url": page}
    assert browser.verified(seen)["now"] == "awarded"
    made_up = browser.verified(
        {**seen, "evidence": "cancelled by council", "best_url": "https://evil.example/"}
    )
    assert (made_up["now"], made_up["best_url"]) == ("unknown", None)


def test_agent_search_finds_words_or_phrases():
    assert places("a tender b", "tender") == [2]
    assert places("the evacuation hub", "evacuation centre") == [4]
    assert places("nothing here", "RFT") == []
