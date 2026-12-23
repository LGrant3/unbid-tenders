"use strict";

const STATES = {
  ACT: "australian capital territory",
  NSW: "new south wales",
  NT: "northern territory",
  QLD: "queensland",
  SA: "south australia",
  TAS: "tasmania",
  VIC: "victoria",
  WA: "western australia",
};
const NO_BIDS = "#no-bids";

const byId = (id) => document.getElementById(id);
const list = byId("list");
const search = byId("search");
const tabs = { all: byId("tab-all"), noBids: byId("tab-no-bids") };

let tenders = [];
let noBidsOnly = false;

/** Text goes in as textContent, so nothing in the data can ever become HTML. */
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function formatDate(iso, month) {
  if (!iso) return "";
  return new Date(`${iso}T12:00`).toLocaleDateString("en-AU", { day: "numeric", month, year: "numeric" });
}

/** The address if it is ordinary https, otherwise null, so a bad link can never run code. */
function safeLink(address) {
  try {
    const url = new URL(address);
    return url.protocol === "https:" && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

/** A state code matches only that state: "wa" is Western Australia, not New South Wales. */
function matches(tender, words) {
  const names = `${tender.state} ${STATES[tender.state] ?? ""} ${tender.council}`.toLowerCase().split(/[\s-]+/);
  return words.every((word) =>
    Object.hasOwn(STATES, word.toUpperCase())
      ? tender.state.toLowerCase() === word
      : names.some((name) => name.startsWith(word)),
  );
}

function rowFor(tender, index) {
  const row = element("button", "row");
  row.type = "button";
  row.style.animationDelay = `${Math.min(index, 10) * 60}ms`;
  const date = formatDate(tender.date, "short");
  const main = element("span", "main");
  main.append(
    element("span", "title", tender.title),
    element("span", "narrow", tender.council),
    element("span", "narrow", date),
  );
  row.append(
    element("span", "state", tender.state),
    main,
    element("span", "council wide", tender.council),
    element("span", "date wide", date),
  );
  row.addEventListener("click", () => show(tender));
  return row;
}

function draw() {
  const words = search.value.toLowerCase().split(/[\s,]+/).filter(Boolean);
  const found = tenders.filter((t) => (!noBidsOnly || t.no_bids) && matches(t, words));
  const empty = tenders.length ? "No tenders found for that state or council." : "No tenders listed yet.";
  list.replaceChildren(...(found.length ? found.map(rowFor) : [element("p", "note", empty)]));
}

function setLink(link, address, label) {
  const href = address && safeLink(address);
  link.hidden = !href;
  if (!href) return link.removeAttribute("href");
  link.href = href;
  link.textContent = label;
}

/** "Page 9", or "Page 9 of the minutes" when the main button opens something else. */
function whereToLook(tender) {
  if (!(tender.page > 1)) return "";
  if (!tender.source) return `Page ${tender.page}`;
  return `Page ${tender.page} of the ${tender.source_link.replace(/View (council |tender )?/, "")}`;
}

function show(tender) {
  byId("tender-council").textContent = `${tender.council}, ${tender.state}`;
  byId("tender-title").textContent = tender.title;
  byId("tender-detail").textContent = tender.detail;
  setLink(byId("tender-link"), tender.url, tender.link);
  setLink(byId("tender-source"), tender.source, `Original source: ${tender.source_link?.replace("View ", "")}`);
  const facts = [
    [tender.date_label, formatDate(tender.date, "long")],
    ["Tender number", tender.reference],
    ["Bids received", tender.bids],
    ["Outcome", tender.no_bids ? "" : "Not awarded"],
    ["Since then", tender.since],
    ["Where to look", whereToLook(tender)],
    ["Last checked", formatDate(tender.checked, "long")],
  ];
  byId("tender-facts").replaceChildren(
    ...facts
      .filter(([, value]) => value)
      .map(([name, value]) => {
        const fact = element("div", "fact");
        fact.append(element("span", "", name), element("b", "", value));
        return fact;
      }),
  );
  byId("tender").showModal();
}

function choose(onlyNoBids, event) {
  const tab = onlyNoBids ? tabs.noBids : tabs.all;
  if (event?.detail) {
    const box = tab.getBoundingClientRect(); // the frost spreads from the fingertip
    tab.style.setProperty("--x", `${event.clientX - box.left}px`);
    tab.style.setProperty("--y", `${event.clientY - box.top}px`);
  }
  tabs.noBids.setAttribute("aria-pressed", onlyNoBids);
  tabs.all.setAttribute("aria-pressed", !onlyNoBids);
  if (noBidsOnly === onlyNoBids) return;
  noBidsOnly = onlyNoBids;
  history.replaceState(null, "", onlyNoBids ? NO_BIDS : location.pathname);
  draw();
  list.classList.remove("thaw");
  void list.offsetWidth; // restarts the animation
  list.classList.add("thaw");
}

async function start() {
  try {
    const reply = await fetch("tenders.json", { cache: "no-cache", credentials: "omit" });
    if (!reply.ok) throw new Error(`status ${reply.status}`);
    tenders = await reply.json();
    draw();
  } catch {
    list.replaceChildren(element("p", "note", "The list could not load. Please try again shortly."));
  }
}

tabs.all.addEventListener("click", (event) => choose(false, event));
tabs.noBids.addEventListener("click", (event) => choose(true, event));
search.addEventListener("input", draw);
byId("about-open").addEventListener("click", () => byId("about").showModal());
for (const dialog of document.querySelectorAll("dialog")) {
  dialog.querySelector(".close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => event.target === dialog && dialog.close());
}
noBidsOnly = location.hash === NO_BIDS;
choose(noBidsOnly);
start();
