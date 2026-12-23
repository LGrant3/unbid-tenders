"""Score the model against hand-read passages, next to a plain keyword search.
  python -m evals.run            keyword baseline only, free
  python -m evals.run --model    also runs the reader model (needs an API key, a few cents)"""
import json, sys
from pathlib import Path

L = json.loads(Path("evals/labelled.json").read_text())
WANT = "no_bids"

def score(name, guesses):
    tp = sum(g == WANT == l["expected"] for g, l in zip(guesses, L)); said = guesses.count(WANT); real = sum(l["expected"] == WANT for l in L)
    print(f"{name:<16} said no-bids {said:>3} | right {tp:>3} | precision {tp / max(said, 1):.0%} | recall {tp / real:.0%}")

score("keyword search", [l["keyword_guess"] for l in L])
if "--model" in sys.argv:
    import anthropic
    from scout.judge import Meter, READER, ask, problems
    client, meter, out = anthropic.Anthropic(), Meter(), []
    for l in L:
        f = ask(client, meter, READER, l); g = f.verdict if f and not (f.verdict != "other" and problems(f, l)) else "other"
        out.append("old" if g == WANT and l["expected"] == "old" else g)       # age is judged later, by code
        if out[-1] != l["expected"] and WANT in (out[-1], l["expected"]): print("MISS", l["council"], "| expected", l["expected"], "| got", out[-1], "|", l["phrase"])
    score("reader model", out); print(f"about US${meter.usd:.3f}")
