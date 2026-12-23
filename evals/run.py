"""Score the reader model against hand-read passages, next to a plain keyword search.

python -m evals.run            # keyword search only, free
python -m evals.run --model    # also runs the reader model. Needs an API key and costs a few cents
"""

import argparse
import json
from pathlib import Path

PASSAGES = json.loads((Path(__file__).parent / "labelled.json").read_text(encoding="utf-8"))
WANT = "no_bids"


def report(name, guesses):
    expected = [p["expected"] for p in PASSAGES]
    said, real = guesses.count(WANT), expected.count(WANT)
    right = sum(g == e == WANT for g, e in zip(guesses, expected, strict=True))
    print(f"{name}: said no bids {said}, right {right}", end="")
    print(f", precision {right / max(said, 1):.0%}, recall {right / real:.0%}")


def run_model():
    import anthropic

    from scout.judge import READER, Meter, ask, problems

    client, meter, guesses = anthropic.Anthropic(), Meter(), []
    for p in PASSAGES:
        finding = ask(client, meter, READER, p)
        guess = finding.verdict if finding else "other"
        if guess != "other" and problems(finding, p):
            guess = "other"
        if guess == WANT and p["expected"] == "old":
            guess = "old"  # age is judged later, by code
        if guess != p["expected"] and WANT in (guess, p["expected"]):
            print("MISS", p["council"], "| expected", p["expected"], "| got", guess, "|", p["phrase"])
        guesses.append(guess)
    report("reader model", guesses)
    print(meter)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", action="store_true", help="also run the reader model")
    args = parser.parse_args()
    report("keyword search", [p["keyword_guess"] for p in PASSAGES])
    if args.model:
        run_model()


if __name__ == "__main__":
    main()
