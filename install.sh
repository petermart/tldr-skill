#!/usr/bin/env bash
# Install the TL;DR skill and spoken summaries for Claude Code. macOS and Linux.
# Safe to re-run: it updates the skill files, keeps your config.env, and never adds a hook twice.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: ./install.sh [options]
  --backend mlx|onnx|none   Local voice backend. Default: mlx on Apple Silicon, onnx elsewhere.
                            none = skip the local voice (uses a cloud key or the system voice).
  --link                    Symlink the skill files to this repo instead of copying (for editing).
  --no-hook                 Don't add the hooks (Stop for TL;DR, UserPromptSubmit for the acknowledgement) to settings.json.
  --no-claude-md            Don't add the always-on rule to CLAUDE.md.
  --no-test                 Don't play a test line at the end.
Claude's config dir is $CLAUDE_CONFIG_DIR, or ~/.claude.
EOF
}

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
SKILL="$CLAUDE_DIR/skills/tldr"
BACKEND="" LINK=0 HOOK=1 CLAUDE_MD=1 TEST=1

while [ $# -gt 0 ]; do
  case "$1" in
    --backend) BACKEND="$2"; shift ;;
    --link) LINK=1 ;;
    --no-hook) HOOK=0 ;;
    --no-claude-md) CLAUDE_MD=0 ;;
    --no-test) TEST=0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1"; usage; exit 1 ;;
  esac
  shift
done

say_step() { printf '\n==> %s\n' "$*"; }
OS="$(uname -s)" ARCH="$(uname -m)"
if [ -z "$BACKEND" ]; then
  if [ "$OS" = Darwin ] && [ "$ARCH" = arm64 ]; then BACKEND=mlx; else BACKEND=onnx; fi
fi
case "$BACKEND" in mlx|onnx|none) ;; *) echo "--backend must be mlx, onnx or none"; exit 1 ;; esac
if [ "$BACKEND" = mlx ] && { [ "$OS" != Darwin ] || [ "$ARCH" != arm64 ]; }; then
  echo "mlx needs an Apple Silicon Mac; use --backend onnx"; exit 1
fi
command -v python3 >/dev/null || { echo "python3 is required"; exit 1; }

say_step "Skill files -> $SKILL"
mkdir -p "$SKILL"
for f in SKILL.md speak-tldr.py kokoro_onnx_synth.py roger-that.py; do
  rm -f "$SKILL/$f"
  if [ "$LINK" = 1 ]; then ln -s "$REPO/skill/$f" "$SKILL/$f"; else cp "$REPO/skill/$f" "$SKILL/$f"; fi
done
cp "$REPO/skill/config.env.example" "$SKILL/config.env.example"
if [ ! -f "$SKILL/config.env" ]; then
  cp "$REPO/skill/config.env.example" "$SKILL/config.env"
  chmod 600 "$SKILL/config.env"
  echo "Created config.env (edit it to change voice or add a key)."
else
  echo "Kept your existing config.env."
fi

if [ "$BACKEND" != none ]; then
  say_step "Python environment for Kokoro ($BACKEND backend)"
  VENV="$SKILL/.venv"
  if command -v uv >/dev/null; then
    [ -x "$VENV/bin/python" ] || uv venv --quiet --python 3.12 "$VENV"
    PIP=(uv pip install --quiet --python "$VENV/bin/python")
  else
    PY=""
    for c in python3.12 python3.11 python3.10 python3.13 python3; do
      if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(not (3,10) <= sys.version_info[:2] <= (3,13))'; then PY="$c"; break; fi
    done
    [ -n "$PY" ] || { echo "Need Python 3.10-3.13, or install uv (https://docs.astral.sh/uv/) and re-run."; exit 1; }
    [ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV"
    "$VENV/bin/python" -m pip install --quiet --upgrade pip
    PIP=("$VENV/bin/python" -m pip install --quiet)
  fi

  if [ "$BACKEND" = mlx ]; then
    "${PIP[@]}" mlx-audio "misaki[en]" pip
    say_step "Downloading Kokoro-82M (MLX, about 330 MB) and its English text model"
    "$VENV/bin/python" -m mlx_audio.tts.generate --model mlx-community/Kokoro-82M-bf16 --text "Ready." \
      --voice bm_lewis --lang_code b --output_path "$(mktemp -d)" --join_audio >/dev/null 2>&1 \
      || { echo "Kokoro warm-up failed; run it by hand to see why:"; echo "  $VENV/bin/python -m mlx_audio.tts.generate --model mlx-community/Kokoro-82M-bf16 --text hi --voice bm_lewis --lang_code b"; exit 1; }
  else
    "${PIP[@]}" kokoro-onnx numpy
    say_step "Downloading Kokoro-82M (ONNX, about 340 MB)"
    mkdir -p "$SKILL/models"
    BASE="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
    for f in kokoro-v1.0.onnx voices-v1.0.bin; do
      if [ ! -s "$SKILL/models/$f" ]; then
        if command -v curl >/dev/null; then curl -fL --progress-bar -o "$SKILL/models/$f.part" "$BASE/$f"
        else python3 -c 'import sys,urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' "$BASE/$f" "$SKILL/models/$f.part"; fi
        mv "$SKILL/models/$f.part" "$SKILL/models/$f"
      fi
    done
  fi
  echo "$BACKEND" > "$VENV/tldr-backend"
fi

if [ "$HOOK" = 1 ]; then
  say_step "Hooks in $CLAUDE_DIR/settings.json"
  python3 - "$CLAUDE_DIR/settings.json" "$SKILL/speak-tldr.py" <<'PY'
import json, os, shutil, sys
path, script = sys.argv[1], sys.argv[2]
data = {}
if os.path.exists(path):
    with open(path) as f:
        data = json.load(f)
    shutil.copy(path, path + ".bak-tldr")
stop = data.setdefault("hooks", {}).setdefault("Stop", [])
for group in stop:  # drop any older copy of this hook
    group["hooks"] = [h for h in group.get("hooks", []) if "speak-tldr.py" not in h.get("command", "")]
stop[:] = [g for g in stop if g.get("hooks")]
stop.append({"hooks": [{"type": "command", "command": f'python3 "{script}" 2>/dev/null || true',
                        "async": True, "timeout": 120}]})
# instant "Ok / On it" acknowledgement when a message is sent (roger-that.py, same folder)
roger = os.path.join(os.path.dirname(script), "roger-that.py")
ups = data["hooks"].setdefault("UserPromptSubmit", [])
for group in ups:
    group["hooks"] = [h for h in group.get("hooks", []) if "roger-that.py" not in h.get("command", "")]
ups[:] = [g for g in ups if g.get("hooks")]
if os.path.exists(roger):
    ups.append({"hooks": [{"type": "command", "command": f'python3 "{roger}" >/dev/null 2>&1 || true'}]})
os.makedirs(os.path.dirname(path), exist_ok=True)
with open(path, "w") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
print("Hooks added: Stop (TL;DR) and UserPromptSubmit (acknowledgement). Backup at settings.json.bak-tldr.")
PY
fi

if [ "$CLAUDE_MD" = 1 ]; then
  say_step "Always-on rule in $CLAUDE_DIR/CLAUDE.md"
  MD="$CLAUDE_DIR/CLAUDE.md"
  if grep -qsE "tldr-skill:rule|skills/tldr/SKILL.md" "$MD"; then
    echo "Already there."
  else
    { [ -s "$MD" ] && echo; cat <<'EOF'
<!-- tldr-skill:rule -->
- TL;DR: end every long or wall-of-text response (and the end of any multi-step task) with a final line `TL;DR: <1-2 plain spoken sentences>`. No code, paths, links or markdown in it; it is read aloud by a Stop hook. Skip it on short replies. Details: ~/.claude/skills/tldr/SKILL.md
EOF
    } >> "$MD"
    echo "Added."
  fi
fi

command -v ffmpeg >/dev/null || echo "Note: ffmpeg not found. Voice effects (TLDR_AUDIO_FX) are skipped without it."

if [ "$TEST" = 1 ]; then
  say_step "Test"
  python3 "$SKILL/speak-tldr.py" --say "The summary voice is installed and ready." \
    && echo "If you heard it, you're done. Restart Claude Code (or open /hooks once) to load the hook." \
    || echo "Test failed; see $(python3 -c 'import tempfile,os;print(os.path.join(tempfile.gettempdir(),"claude-tldr","log.txt"))')"
fi
