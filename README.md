# claude-tldr-voice

Spoken TL;DR summaries for [Claude Code](https://claude.com/claude-code).

After a long response, Claude ends with one line:

```
TL;DR: Fixed the pricing bug, and the draft PR link is ready for you to open.
```

A Stop hook then reads that line aloud on your computer. By default it uses [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), a small open-source voice model that runs locally: no API key, no internet after setup. The default voice blends two British male voices (`bm_lewis` and `bm_fable`), slightly slower and lower, with a light "AI assistant" effect.


**Instant acknowledgement:** a `UserPromptSubmit` hook also plays a short pre-rendered "Ok" / "On it" / "Roger that" in the same voice the moment you send a message, so you know it heard you. Turn it off with `ROGER_MUTE=1` in `config.env`.

## Install

```bash
git clone <this repo> claude-tldr-voice
cd claude-tldr-voice
./install.sh
```

Then restart Claude Code, or open `/hooks` once to reload settings.

The installer:

1. Copies the skill to `~/.claude/skills/tldr/` (`SKILL.md`, `speak-tldr.py`, `kokoro_onnx_synth.py`).
2. Creates `config.env` there from `config.env.example` the first time. Later runs keep your copy.
3. Builds a Python environment at `~/.claude/skills/tldr/.venv` and downloads Kokoro:
   - **Apple Silicon Mac:** the MLX build (`mlx-audio`), about 330 MB of model plus about 1.2 GB of packages.
   - **Linux, Intel Mac, WSL:** the ONNX build (`kokoro-onnx`), about 340 MB of model plus about 200 MB of packages.
4. Adds an async Stop hook to `~/.claude/settings.json`, keeping your other hooks. A backup is saved as `settings.json.bak-tldr`.
5. Adds the always-on TL;DR rule to `~/.claude/CLAUDE.md`.
6. Plays a test line.

Re-running `./install.sh` updates everything in place.

### Requirements

- Python 3 (any version, for the hook), plus [uv](https://docs.astral.sh/uv/) or Python 3.10 to 3.13 for the voice environment. uv is easiest, because it fetches the right Python itself.
- `ffmpeg` for the voice effects. Without it, speech still works, just without the effect.
- **Linux:** an audio player: `pw-play` (PipeWire), `paplay` (PulseAudio), `aplay` (ALSA) or `ffplay`. On Debian or Ubuntu: `sudo apt install ffmpeg pulseaudio-utils`.
- **WSL:** works through WSLg's PulseAudio on Windows 11.

### Options

```
./install.sh --backend onnx    # force the ONNX build (e.g. on a Mac, to match Linux)
./install.sh --backend none    # no local voice; use a cloud key or the system voice
./install.sh --link            # symlink the skill files to this repo, for editing
./install.sh --no-hook --no-claude-md --no-test
```

Set `CLAUDE_CONFIG_DIR` to install somewhere other than `~/.claude`.

## Settings

Edit `~/.claude/skills/tldr/config.env`. Changes apply on the next summary.

| Setting | What it does |
|---|---|
| `TLDR_KOKORO_VOICE` | Voice name, or several joined by commas to blend them. Try `af_heart`, `bf_emma`, `bm_george`, `bm_lewis`, `am_michael`. The [full list is on Kokoro's model page](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md). |
| `TLDR_KOKORO_LANG` | `a` for American English, `b` for British English. |
| `TLDR_KOKORO_SPEED` | `1.0` is normal. |
| `TLDR_AUDIO_FX` | `jarvis` (light room and presence), `jarvis2` (lower, more digital), any ffmpeg `-af` filter, or blank. |
| `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ELEVENLABS_API_KEY` | Optional cloud voices. The first key that's set wins over Kokoro, and the summary text is sent to that service. |
| `TLDR_ENGINE` | Force one engine: `gemini`, `openai`, `eleven`, `kokoro` or `system`. |
| `TLDR_MUTE=1` | Silence. |

Try a voice without waiting for a summary:

```bash
python3 ~/.claude/skills/tldr/speak-tldr.py --say "Good evening. The build is green."
```

If nothing plays, check the log at `$TMPDIR/claude-tldr/log.txt` (`/tmp/claude-tldr/log.txt` on Linux).

## How it works

- `SKILL.md` and the `CLAUDE.md` rule tell Claude to finish long replies with a `TL;DR:` line written to be spoken: plain words, no code or links.
- The Stop hook runs `speak-tldr.py` asynchronously after each turn, so it never slows Claude down. The script reads the session transcript, takes the last `TL;DR:` line, removes markdown, and synthesizes it. It then plays the audio in the background, stopping any summary still playing. Replies without the line stay silent, and the same line is never spoken twice.
- Speech starts about 2 to 4 seconds after the reply, mostly Python start-up time.

## Uninstall

```bash
./uninstall.sh          # removes the hook, the CLAUDE.md rule and the skill; keeps config.env
./uninstall.sh --purge  # also deletes config.env
```

On Macs, the MLX model stays in the Hugging Face cache (`~/.cache/huggingface/hub/models--mlx-community--Kokoro-82M-bf16`). Delete it by hand if you want the space back.
