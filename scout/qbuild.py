"""QBuild eTender, for Queensland Government building work. Its public cancelled list prints the reason.

python -m scout.qbuild
"""

import re
from datetime import datetime

from .common import FIRST_YEAR
from .fetch import Portal
from .portals import clean, overlap, save, similar, soup_of

BASE = "https://etender.hpw.qld.gov.au/public/"
NO_OFFERS = re.compile(
    r"\b(?:no|nil|zero|0)\s+(?:\w+\s+){0,2}?"
    r"(?:offers?|tenders?|bids?|responses?|submissions?|quotes?|quotations?|tenderers?|tender offers?)\b",
    re.I,
)
# "No conforming offers" means somebody did offer.
SOME_OFFERS = re.compile(
    r"conforming|suitable|acceptable|compliant|longer|valid"
    r"|no tenders? (?:was|were|will be|to be)?\s*(?:accepted|awarded)",
    re.I,
)
WITHDREW = re.compile(r"withdr[ae]w", re.I)
PRICE = re.compile(r"value for money|higher than|viable option|pricing received outside", re.I)


def no_offers(reason):
    return bool(NO_OFFERS.search(reason)) and not SOME_OFFERS.search(reason)


def failed(reason):
    """Why nothing was accepted, when offers did come in.

    None for cancellations over age, scope or a client's change of mind.
    """
    if reason.strip().lower() == "tender withdrawn":
        return None
    if WITHDREW.search(reason):
        return "Every supplier that made an offer withdrew it, so QBuild cancelled the tender."
    if PRICE.search(reason):
        return "QBuild received offers but cancelled the tender because of price or value."
    return None


def iso(day):
    return datetime.strptime(day, "%d/%m/%Y").date().isoformat()


def cancelled(soup):
    """{id: tender} from one page of the cancelled list."""
    grid, out = soup.find(id=re.compile("gvTenders$")), {}
    links = grid.find_all("a", href=re.compile(r"TenderDetailsCancelled\.aspx\?tid=\d+")) if grid else []
    for a in links:
        tid = re.search(r"tid=(\d+)", a["href"])[1]
        if tid in out:  # each tender has two links: its number, then its title
            out[tid]["title"] = clean(a)
            continue
        row = a.find_parent("tr")
        while row is not None and row.find_parent("table") is not grid:
            row = row.find_parent("tr")
        m = re.search(r"Reason:\s*(.*?)\s*Date:\s*(\d{1,2}/\d{1,2}/\d{4})", clean(row))
        out[tid] = {
            "number": clean(a),
            "title": clean(a),
            "reason": m[1] if m else "",
            "cancelled": iso(m[2]) if m else None,
        }
    return out


def titles(soup):
    """{id: title} from one page of any other list."""
    links = soup.find_all("a", href=re.compile(r"tid=\d+"))
    return {re.search(r"tid=(\d+)", a["href"])[1]: clean(a) for a in links if len(clean(a)) > 14}


def next_page(soup, page):
    """The form fields that ask for a page, with the filters exactly as the site set them."""
    data = {
        i["name"]: i.get("value", "") for i in soup.find_all("input", {"type": "hidden"}) if i.get("name")
    }
    data |= {"__EVENTTARGET": "ctl00$ContentPlaceHolder1$gvTenders", "__EVENTARGUMENT": f"Page${page}"}
    for s in soup.find_all("select"):
        chosen = s.find("option", selected=True) or s.find("option")
        if s.get("name") and chosen:
            data[s["name"]] = chosen.get("value", chosen.get_text())
    return data


def listing(portal, name, read):
    """Every page of one public list, joined."""
    path, found, page = f"TendersListing{name}.aspx", {}, 1
    soup = soup_of(portal.read(path))
    while True:
        new = {k: v for k, v in read(soup).items() if k not in found}
        found |= new
        page += 1
        if not new or f"Page${page}'" not in str(soup).replace("&#39;", "'"):
            return found
        soup = soup_of(portal.read(path, "POST", data=next_page(soup, page)))


def main():
    with Portal(BASE) as portal:
        gone = listing(portal, "Cancelled", cancelled)
        if not gone:
            raise SystemExit("The cancelled list came back empty. The page has probably changed.")
        others = {
            tid: (where, title)
            for where in ("Current", "UnderReview", "Accepted")
            for tid, title in listing(portal, where, titles).items()
        }
        for tid, t in gone.items():
            none = no_offers(t["reason"])
            why = (
                f"QBuild cancelled this tender. Its notice says: {t['reason']}"
                if none
                else failed(t["reason"])
            )
            if not why:
                continue
            path = f"TenderDetailsCancelled.aspx?tid={tid}"
            text = clean(soup_of(portal.read(path)))
            closed = re.search(r"Closing Date/Time : (\d{1,2}/\d{1,2}/\d{4})", text)
            closed = iso(closed[1]) if closed else None
            if (closed or t["cancelled"]) < str(FIRST_YEAR):
                continue
            area = re.search(r"Local Authorities : (.*?) Tender Category", text)
            area = area[1].strip() if area else ""
            # A job that is listed again always has a higher id.
            newer = [
                (overlap(t["title"], title), f"{where} {other} {title[:90]}")
                for other, (where, title) in others.items()
                if int(other) > int(tid) and similar(t["title"], title)
            ]
            match = max(newer)[1] if newer else None
            status = save(
                state="QLD",
                buyer=f"QBuild, {area} area" if area else "QBuild",
                number=t["number"],
                title=t["title"],
                closed=closed,
                decided=t["cancelled"],
                summary=why,
                quote=t["reason"],
                url=BASE + path,
                verdict="no_bids" if none else "not_awarded",
                match=match,
            )
            if status == "review":
                print("CHECK", t["number"], "|", t["title"][:80], "|", match or "")
    print(
        f"{len(gone)} cancelled tenders, {sum(no_offers(t['reason']) for t in gone.values())} with no offers"
    )


if __name__ == "__main__":
    main()
