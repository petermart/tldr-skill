#!/usr/bin/env bash
# Remove the TL;DR skill, its Stop hook and its CLAUDE.md rule.
# Keeps config.env unless you pass --purge. Model files in the Hugging Face cache (MLX) are left alone.
set -euo pipefail
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
SKILL="$CLAUDE_DIR/skills/tldr"
PURGE=0; [ "${1:-}" = --purge ] && PURGE=1

if [ -f "$CLAUDE_DIR/settings.json" ]; then
  python3 - "$CLAUDE_DIR/settings.json" <<'PY'
import json, sys
path = sys.argv[1]
data = json.load(open(path))
stop = data.get("hooks", {}).get("Stop", [])
for g in stop:
    g["hooks"] = [h for h in g.get("hooks", []) if "speak-tldr.py" not in h.get("command", "")]
stop[:] = [g for g in stop if g.get("hooks")]
if not stop:
    data.get("hooks", {}).pop("Stop", None)
ups = data.get("hooks", {}).get("UserPromptSubmit", [])
for g in ups:
    g["hooks"] = [h for h in g.get("hooks", []) if "roger-that.py" not in h.get("command", "")]
ups[:] = [g for g in ups if g.get("hooks")]
if not ups:
    data.get("hooks", {}).pop("UserPromptSubmit", None)
json.dump(data, open(path, "w"), indent=2)
print("Removed the hooks.")
PY
fi

MD="$CLAUDE_DIR/CLAUDE.md"
if grep -qs "tldr-skill:rule" "$MD"; then
  python3 - "$MD" <<'PY'
import re, sys
p = sys.argv[1]
s = open(p).read()
s = re.sub(r"\n?<!-- tldr-skill:rule -->\n[^\n]*\n?", "\n", s)
open(p, "w").write(s.strip("\n") + "\n" if s.strip() else "")
print("Removed the CLAUDE.md rule.")
PY
fi

if [ -d "$SKILL" ]; then
  if [ "$PURGE" = 1 ]; then rm -rf "$SKILL"; echo "Deleted $SKILL."
  else
    find "$SKILL" -mindepth 1 -maxdepth 1 ! -name config.env -exec rm -rf {} +
    echo "Deleted the skill files; kept $SKILL/config.env (use --purge to delete it too)."
  fi
fi
