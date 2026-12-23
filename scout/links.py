"""Work out which page of a long PDF a listing comes from, so nobody has to scroll through council minutes.

python -m scout.links      # only fills in findings that are missing it
"""

import asyncio
import re

from .common import DATA, dump, load, squash
from .fetch import Site, async_client, pdf_text
from .safety import host_of

COMMON = {"tender", "council", "supply", "upgrade", "construction", "design", "services", "works"}


def find_page(pages, quote, title, reference):
    """1-based page holding the quote. If the quote repeats, the page that also names this tender wins."""
    wanted, ref = squash(quote), re.sub(r"\W", "", reference or "").lower()
    names = [w for w in re.findall(r"[a-z]{4,}", title.lower()) if w not in COMMON]
    best = None
    for number, text in enumerate(pages, 1):
        here = squash(text)
        following = pages[number] if number < len(pages) else ""
        if wanted not in squash(f"{text} {following}"):  # a quote can run over the page break
            continue
        has_ref = len(ref) > 4 and ref in here.replace(" ", "")
        rank = (has_ref, sum(w in here for w in names), wanted in here)
        if best is None or rank > best[0]:
            best = (rank, number)
    return best[1] if best and (best[0][0] or best[0][1]) else None


async def main():
    async with async_client() as client:
        for path in sorted((DATA / "findings").glob("*.json")):
            f = load(path)
            if "page" in f or not re.search(r"pdf|/documents/|agendas-and-minutes", f["url"], re.I):
                continue
            kind, body, _ = await Site(client, f"https://{host_of(f['url'])}/", {}).get(f["url"])
            if kind != "pdf":
                print("skipped", path.name, kind, body if kind != "html" else "")
                continue
            pages = (await pdf_text(body)).split("\f")
            f["page"] = find_page(pages, f["quote"], f["title"], f.get("reference"))
            dump(path, f)
            print(f["page"], len(pages) - 1, f["council"], "|", f["title"][:50])


if __name__ == "__main__":
    asyncio.run(main())
