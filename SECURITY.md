# Security

## Reporting a problem

Please use **Report a vulnerability** on this repository's Security tab. Don't open a public issue.

## What there is to attack

The live site is static files. It has no server, database, accounts, forms, cookies, analytics or third-party requests, and it collects nothing about visitors. The realistic risks are a hostile page fooling the scanner, bad data reaching the site, and a compromised dependency or GitHub account.

| Risk | What stops it |
|---|---|
| A council page or redirect steers the scanner at a private address | Only public https addresses are opened. Every redirect is checked first, and must stay on the council's site unless it leads to a file (`scout/safety.py`, `scout/fetch.py`) |
| A huge or booby-trapped file | Size, time and memory limits. PDFs are read in a separate process that can't write files |
| A page gives instructions to the AI | Passages are treated as data, hidden characters are removed, and the agent has one read-only tool locked to that council's site. Its claims need an exact quote that code finds in the source |
| Bad text or links reach the site | `scout/publish.py` checks every field and stops the build on anything unexpected. A person approves every update |
| Script injection in the browser | Data is only ever added as text. The content security policy allows this site's own files and nothing else |
| A hijacked package or GitHub Action | Packages are locked by hash and actions by commit. The publishing job installs no packages |
| A leaked secret | There are none in the repository or its workflows |

## What remains

- GitHub Pages can't send custom headers, so another site could show this one inside a frame. There is nothing here to click that changes anything.
- A name that switches to a private address between the check and the connection could get past the address check. The scanner has no credentials or internal network to reach.
- The site links to government pages it doesn't control.
- When passages are judged in a chat session, Claude has more abilities there than the single tool the agent gets. The passages are marked as untrusted, and nothing is published without the owner's approval.
- Whoever controls the owner's GitHub account controls the site.
