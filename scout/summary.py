"""Write the pull request text: what was found, with the proof, so it can be approved from a phone."""
import json, subprocess
from pathlib import Path

changed = subprocess.run(["git", "diff", "--name-only", "HEAD~1", "--", "data/findings"], capture_output=True, text=True).stdout.split()
for p in changed:
    if not Path(p).exists(): continue
    f = json.loads(Path(p).read_text()); c = f.get("check") or {}
    print(f"### {f.get('title') or 'Untitled'}\n{f['council']}, {f['state']} | {f.get('reference') or 'no reference'} | closed {f.get('closed') or c.get('closed') or 'unknown'}\n"
          f"**{f['verdict'].replace('_', ' ')}**, now: {c.get('now', 'not checked').replace('_', ' ')}\n> {f['quote']}\n\n[Source]({f['url']})\n")
print("Merge to publish. To drop one, delete its file in this pull request first.")
