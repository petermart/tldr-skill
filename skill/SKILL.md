---
name: tldr
description: End long or wall-of-text responses with a one-to-two sentence "TL;DR:" line that is also spoken aloud on this machine. Always on. Use for any response longer than a short paragraph, and at the end of any long multi-step task.
---

# TL;DR

The user wants a short spoken summary after long work.

## The rule

When a response is long (more than about 6 lines of prose, a list or table, or the end of a multi-step task), the **last line** of the response is:

```
TL;DR: <one or two plain sentences on what was just done and what's next>
```

- Plain spoken English: no code, paths, links, backticks or markdown. It will be read aloud.
- Say the outcome, not the process: "Fixed the pricing bug and the draft PR link is ready." not "I read five files and then...".
- Include the one thing the user has to do, if any.
- Skip it on short replies (a sentence or two), and when asking a question that needs an answer.
- Only one TL;DR line per response, always last.

## How it's spoken

An async Stop hook in `~/.claude/settings.json` runs `speak-tldr.py` in this folder after every turn. It finds the last `TL;DR:` line and plays it in the background, cutting off any earlier playback. No line, no sound.

Engines, first available wins: Gemini TTS (`GEMINI_API_KEY`), OpenAI TTS (`OPENAI_API_KEY`), ElevenLabs (`ELEVENLABS_API_KEY`), then local Kokoro-82M (installed in `.venv` here; MLX on Apple Silicon, ONNX elsewhere), then the system voice (`say` on macOS, `spd-say`/`espeak-ng` on Linux).

Settings live in `config.env` next to the script: voice (`TLDR_KOKORO_VOICE`, comma-blend allowed), accent (`TLDR_KOKORO_LANG` a=US, b=UK), speed, effect (`TLDR_AUDIO_FX`: `jarvis`, `jarvis2`, or any ffmpeg filter), `TLDR_MUTE=1`. The user sets API keys there themselves; never write a key.

- Test: `python3 ~/.claude/skills/tldr/speak-tldr.py --say "Testing the summary voice."`
- Log: `<system temp dir>/claude-tldr/log.txt`
- Install, update or remove: the `claude-tldr-voice` repo's `install.sh` / `uninstall.sh`.

## Roger that (instant acknowledgement)

A `UserPromptSubmit` hook in `~/.claude/settings.json` runs `roger-that.py` the moment a message is sent. It plays a short pre-rendered acknowledgement in the same voice and effect ("Ok" about a quarter of the time, otherwise one of 45 others such as "Roger that", "On it", "Looking into it"), with no back-to-back repeats except "Ok". Starting playback takes about 30 ms. Nothing for Claude to write: it is automatic.

- Phrases live in `PHRASES` at the top of `roger-that.py`; clips are cached in `roger-cache/` and rebuild automatically when the phrases or voice settings change (one silent message while it renders).
- Rebuild now: `python3 ~/.claude/skills/tldr/roger-that.py --build`. Hear one: `--test`.
- Off: `ROGER_MUTE=1` in `config.env` (`TLDR_MUTE=1` silences both).
