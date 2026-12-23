"""Paths, dates and small helpers shared by every stage. Standard library only."""

import json
import re
from datetime import date, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
USER_AGENT = "UnbidTendersBot/0.2 (+https://github.com/LGrant3/unbid-tenders)"
FIRST_YEAR = date.today().year - 1  # tenders older than last calendar year are never collected


def worth_judging_from(today=None):
    """The oldest year worth spending tokens on. The site keeps a tender for a year, so late in the year anything
    dated only last year is about to drop off."""
    return ((today or date.today()) - timedelta(365 - 45)).year


def load(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def dump(path, value, indent=1):
    """Write to a temporary file first, so a run that is cut off can't leave half a file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(value, indent=indent, ensure_ascii=False), encoding="utf-8")
    part.replace(path)


def squash(text):
    """Lower case, with punctuation and spacing removed, for comparing quotes with their source."""
    return re.sub(r"[\W_]+", " ", text or "").lower().strip()


def slug(text):
    """A safe file name: only a-z, 0-9 and hyphens, so no input can point outside the folder."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:90].strip("-")
