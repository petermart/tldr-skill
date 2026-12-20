#!/usr/bin/env python3
"""Claude Code UserPromptSubmit hook: say a short acknowledgement ("Ok", "Roger that", "On it"...)
the moment a message is sent, in the same voice as the TL;DR.

Phrases are pre-rendered once into roger-cache/<settings hash>/ so playback starts almost at once.
The cache rebuilds itself automatically in the background when the voice settings or phrase list change.
Uses config.env (voice, speed, effect) and the player from speak-tldr.py in this folder.

  python3 roger-that.py --build     render every phrase now
  python3 roger-that.py --test      play one random phrase
  ROGER_MUTE=1 in config.env        turn acknowledgements off (TLDR_MUTE=1 silences both)
"""
import hashlib, importlib.util, json, os, random, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_ROOT = os.path.join(HERE, "roger-cache")

# (phrase, weight). "Ok" is deliberately the most common, about a quarter of the time.
PHRASES = [("Ok.", 15)] + [(p, 1) for p in [
    "Roger that.", "On it.", "Doing that now.", "Looking into it.", "Got it.", "Copy that.",
    "Sure thing.", "Will do.", "Understood.", "Right away.", "Coming right up.", "Let me take a look.",
    "Checking now.", "Give me a moment.", "Working on it.", "You got it.", "Alright.", "Sounds good.",
    "Noted.", "Copy.", "Affirmative.", "Aye aye.", "Got it, on it.", "Let me check.", "Taking a look.",
    "One moment.", "Starting now.", "Okay, on it.", "Alright, let's see.", "Let me dig in.",
    "Message received.", "Consider it done.", "Okay, looking.", "Right, on it.", "Got it, one sec.",
    "Leave it with me.", "Let's do it.", "No problem.", "Sure, one sec.", "Okay, checking.",
    "Gotcha.", "Absolutely.", "On the case.", "Okay, let me see.", "Mm-hmm, on it.",
]]

_spec = importlib.util.spec_from_file_location("speak_tldr", os.path.join(HERE, "speak-tldr.py"))
tl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tl)


def settings_key():
    keys = ["TLDR_KOKORO_VOICE", "TLDR_KOKORO_LANG", "TLDR_KOKORO_SPEED", "TLDR_AUDIO_FX"]
    blob = json.dumps([[k, os.environ.get(k, "")] for k in keys] + [p for p, _ in PHRASES])
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def cache_dir():
    return os.path.join(CACHE_ROOT, settings_key())


def wav_for(i):
    return os.path.join(cache_dir(), f"{i:02d}.wav")


RENDER = r"""
import os, sys, json, wave, numpy as np
from kokoro_onnx import Kokoro
here, out_dir, voice, lang, speed = sys.argv[1:6]
phrases = json.load(sys.stdin)
k = Kokoro(os.path.join(here, "models", "kokoro-v1.0.onnx"), os.path.join(here, "models", "voices-v1.0.bin"))
names = [v.strip() for v in voice.split(",") if v.strip()]
style = names[0] if len(names) == 1 else np.mean([k.get_voice_style(n) for n in names], axis=0)
for i, text in enumerate(phrases):
    s, rate = k.create(text, voice=style, speed=float(speed), lang={"a": "en-us", "b": "en-gb"}.get(lang, lang))
    with wave.open(os.path.join(out_dir, f"{i:02d}-raw.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes((np.clip(s, -1, 1) * 32767).astype("<i2").tobytes())
"""


def build():
    out = cache_dir()
    lock = out + ".building"
    if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 600:
        return  # another build is running
    os.makedirs(out, exist_ok=True)
    open(lock, "w").close()
    try:
        texts = [p for p, _ in PHRASES]
        subprocess.run([tl.VENV_PY, "-c", RENDER, HERE, out, os.environ.get("TLDR_KOKORO_VOICE", "af_heart"),
                        os.environ.get("TLDR_KOKORO_LANG", "a"), os.environ.get("TLDR_KOKORO_SPEED", "1.0")],
                       input=json.dumps(texts).encode(), check=True, timeout=600,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for i in range(len(texts)):
            raw = os.path.join(out, f"{i:02d}-raw.wav")
            final = tl.apply_fx(raw)
            os.replace(final, wav_for(i))
            if os.path.exists(raw):
                os.remove(raw)
        # drop caches for old settings
        for d in os.listdir(CACHE_ROOT):
            p = os.path.join(CACHE_ROOT, d)
            if os.path.isdir(p) and p != out:
                subprocess.run(["rm", "-rf", p])
        tl.log(f"roger: built {len(texts)} phrases in {out}")
    finally:
        os.remove(lock)


def pick():
    last_file = os.path.join(tl.STATE, "roger-last")
    try:
        last = int(open(last_file).read())
    except Exception:
        last = -1
    idx = list(range(len(PHRASES)))
    weights = [w for _, w in PHRASES]
    i = random.choices(idx, weights)[0]
    while i == last and i != 0:  # no back-to-back repeats, except "Ok"
        i = random.choices(idx, weights)[0]
    open(last_file, "w").write(str(i))
    return i


def play(i):
    tl.stop_previous()
    p = subprocess.Popen(tl.play_cmd(wav_for(i)), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    open(tl.PIDFILE, "w").write(str(p.pid))
    return p


def main():
    tl.load_config()
    if os.environ.get("TLDR_MUTE") == "1" or os.environ.get("ROGER_MUTE") == "1":
        return
    try:
        hook = json.load(sys.stdin)
    except Exception:
        hook = {}
    if not (hook.get("prompt") or "").strip():
        return
    i = pick()
    if os.path.exists(wav_for(i)):
        play(i)
    else:  # first run or settings changed: render in the background, stay silent this once
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--build"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if arg == "--build":
            tl.load_config(); build()
        elif arg == "--test":
            tl.load_config(); i = pick(); print(PHRASES[i][0]); play(i).wait()
        else:
            main()
    except Exception as e:
        tl.log(f"roger error: {e!r}")
