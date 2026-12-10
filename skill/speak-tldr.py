#!/usr/bin/env python3
"""Claude Code Stop hook: speak the last response's "TL;DR:" line aloud.

Reads the hook JSON on stdin, finds the last assistant text in the transcript,
pulls out the TL;DR line, and plays it in the background (stopping any earlier
playback). Silent if there's no TL;DR line. Works on macOS and Linux.

Voice engine, first available wins (set TLDR_ENGINE to force one):
  gemini  - needs GEMINI_API_KEY      (Gemini TTS, voice TLDR_GEMINI_VOICE, default Kore)
  openai  - needs OPENAI_API_KEY      (gpt-4o-mini-tts, voice TLDR_OPENAI_VOICE, default sage)
  eleven  - needs ELEVENLABS_API_KEY  (voice TLDR_ELEVEN_VOICE)
  kokoro  - local Kokoro-82M in ./.venv, installed by install.sh
            backend TLDR_KOKORO_BACKEND: mlx (Apple Silicon) or onnx (everything else)
  system  - macOS `say`, or espeak-ng / spd-say on Linux

Options live in config.env next to this script (KEY=VALUE lines). TLDR_MUTE=1 turns speech off.
Test: python3 speak-tldr.py --say "Hello there."
"""
import base64, hashlib, json, os, platform, re, shutil, signal, subprocess, sys, tempfile, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(tempfile.gettempdir(), "claude-tldr")
os.makedirs(STATE, exist_ok=True)
PIDFILE = os.path.join(STATE, "player.pid")
LASTFILE = os.path.join(STATE, "last.sha")
LOG = os.path.join(STATE, "log.txt")
VENV_PY = os.path.join(HERE, ".venv", "Scripts" if os.name == "nt" else "bin", "python")
IS_MAC = platform.system() == "Darwin"

FX_PRESETS = {
    # light room and presence
    "jarvis": "highpass=f=110,equalizer=f=3000:t=q:w=1.2:g=3,aecho=0.8:0.6:18|34:0.18|0.10,volume=1.1",
    # one semitone lower, crisper, faint flanger, tight echo
    "jarvis2": ("asetrate=24000*0.944,aresample=24000,atempo=1.059,highpass=f=120,lowpass=f=9500,"
                "equalizer=f=2800:t=q:w=1:g=4,equalizer=f=250:t=q:w=1:g=-2,"
                "flanger=delay=1:depth=0.6:regen=0:width=20:speed=0.3,aecho=0.8:0.55:14|29:0.2|0.12,volume=1.2"),
}


def log(msg):
    try:
        with open(LOG, "a") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def load_config():
    path = os.path.join(HERE, "config.env")
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# ---------- finding the TL;DR ----------

def last_assistant_text(transcript):
    text = ""
    with open(transcript, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("type") != "assistant":
                continue
            content = (e.get("message") or {}).get("content")
            if isinstance(content, list):
                parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
                if any(p.strip() for p in parts):
                    text = "\n".join(parts)
            elif isinstance(content, str) and content.strip():
                text = content
    return text


TLDR_RE = re.compile(r"(?im)^[\s>*_#-]*TL;?DR[*_]*\s*[:\-]\s*[*_]*\s*(.+)$")


def extract_tldr(text):
    m = None
    for m in TLDR_RE.finditer(text):
        pass
    if not m:
        return None
    s = m.group(1)
    s = re.sub(r"`([^`]*)`", r"\1", s)              # inline code
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)  # links
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"[*_#>]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


# ---------- playback ----------

def stop_previous():
    try:
        pid = int(open(PIDFILE).read().strip())
        os.killpg(pid, signal.SIGTERM)
    except Exception:
        pass


def play_cmd(path):
    if IS_MAC:
        return ["afplay", path]
    for cmd in (["pw-play", path], ["paplay", path], ["aplay", "-q", path],
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path]):
        if shutil.which(cmd[0]):
            return cmd
    raise RuntimeError("no audio player found (install pipewire, pulseaudio-utils, alsa-utils or ffmpeg)")


def apply_fx(wav):
    fx = os.environ.get("TLDR_AUDIO_FX", "").strip()
    if not fx:
        return wav
    if not shutil.which("ffmpeg"):
        log("TLDR_AUDIO_FX set but ffmpeg not found; playing without effect")
        return wav
    out = wav[:-4] + "-fx.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-af", FX_PRESETS.get(fx, fx), out], check=True)
    return out


# ---------- engines ----------

def post_json(url, body, headers):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def write_wav_s16(path, pcm_bytes, rate=24000):
    import wave
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm_bytes)


def synth_gemini(text, out_base):
    model = os.environ.get("TLDR_GEMINI_MODEL", "gemini-2.5-flash-preview-tts")
    body = {
        "contents": [{"parts": [{"text": "Say in a calm, friendly, natural tone: " + text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": os.environ.get("TLDR_GEMINI_VOICE", "Kore")}}},
        },
    }
    raw = post_json(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", body,
                    {"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    data = json.loads(raw)["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
    wav = out_base + ".wav"
    write_wav_s16(wav, base64.b64decode(data))
    return play_cmd(apply_fx(wav))


def synth_openai(text, out_base):
    body = {
        "model": os.environ.get("TLDR_OPENAI_MODEL", "gpt-4o-mini-tts"),
        "voice": os.environ.get("TLDR_OPENAI_VOICE", "sage"),
        "input": text,
        "instructions": "Calm, warm, natural. Like a helpful colleague giving a quick status update.",
        "response_format": "wav",
    }
    wav = out_base + ".wav"
    open(wav, "wb").write(post_json("https://api.openai.com/v1/audio/speech", body,
                                    {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}))
    return play_cmd(wav)


def synth_eleven(text, out_base):
    voice = os.environ.get("TLDR_ELEVEN_VOICE", "21m00Tcm4TlvDq8ikWAM")
    body = {"text": text, "model_id": os.environ.get("TLDR_ELEVEN_MODEL", "eleven_turbo_v2_5")}
    pcm = post_json(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=pcm_24000", body,
                    {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]})
    wav = out_base + ".wav"
    write_wav_s16(wav, pcm)
    return play_cmd(wav)


def kokoro_backend():
    b = os.environ.get("TLDR_KOKORO_BACKEND", "").lower()
    if b:
        return b
    marker = os.path.join(HERE, ".venv", "tldr-backend")
    if os.path.exists(marker):
        return open(marker).read().strip()
    return "mlx" if IS_MAC and platform.machine() == "arm64" else "onnx"


def synth_kokoro(text, out_base):
    voice = os.environ.get("TLDR_KOKORO_VOICE", "af_heart")
    lang = os.environ.get("TLDR_KOKORO_LANG", "a")
    speed = os.environ.get("TLDR_KOKORO_SPEED", "1.0")
    wav = out_base + "-kokoro.wav"
    for f in os.listdir(STATE):
        if f.startswith("tldr-kokoro"):
            os.remove(os.path.join(STATE, f))
    if kokoro_backend() == "mlx":
        subprocess.run([VENV_PY, "-m", "mlx_audio.tts.generate",
                        "--model", os.environ.get("TLDR_KOKORO_MODEL", "mlx-community/Kokoro-82M-bf16"),
                        "--text", text, "--voice", voice, "--lang_code", lang, "--speed", speed,
                        "--output_path", STATE, "--file_prefix", "tldr-kokoro", "--join_audio"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90,
                       env={**os.environ, "HF_HUB_OFFLINE": "1"})
    else:
        subprocess.run([VENV_PY, os.path.join(HERE, "kokoro_onnx_synth.py"), "--text", text, "--voice", voice,
                        "--lang", lang, "--speed", speed, "--out", wav],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
    if not os.path.exists(wav):
        raise RuntimeError("kokoro produced no audio")
    return play_cmd(apply_fx(wav))


PREFERRED_SAY = ["Ava (Premium)", "Zoe (Premium)", "Evan (Premium)", "Nathan (Premium)", "Jamie (Premium)",
                 "Ava (Enhanced)", "Zoe (Enhanced)", "Evan (Enhanced)", "Samantha (Enhanced)", "Daniel (Enhanced)",
                 "Samantha", "Daniel"]


def system_cmd(text):
    if IS_MAC:
        voice = os.environ.get("TLDR_SAY_VOICE")
        if not voice:
            try:
                listing = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
                names = {re.split(r"\s{2,}", l.strip())[0] for l in listing.splitlines() if l.strip()}
                voice = next((v for v in PREFERRED_SAY if v in names), None)
            except Exception:
                voice = None
        return ["say"] + (["-v", voice] if voice else []) + ["-r", os.environ.get("TLDR_SAY_RATE", "185"), text]
    if shutil.which("spd-say"):
        return ["spd-say", "-w", text]
    for exe in ("espeak-ng", "espeak"):
        if shutil.which(exe):
            return [exe, text]
    raise RuntimeError("no system speech engine found")


def build_player(text):
    out_base = os.path.join(STATE, "tldr")
    forced = os.environ.get("TLDR_ENGINE", "").lower()
    engines = [("gemini", "GEMINI_API_KEY", synth_gemini), ("openai", "OPENAI_API_KEY", synth_openai),
               ("eleven", "ELEVENLABS_API_KEY", synth_eleven), ("kokoro", None, synth_kokoro)]
    for name, env, fn in engines:
        available = os.environ.get(env) if env else os.path.exists(VENV_PY)
        if forced in ("", name) and available:
            try:
                return fn(text, out_base)
            except Exception as e:
                log(f"{name} failed: {e!r}; falling back to system voice")
                break
    return system_cmd(text)


def speak(text):
    stop_previous()
    cmd = build_player(text)
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    open(PIDFILE, "w").write(str(p.pid))
    log(f"spoke via {cmd[0]}: {text}")
    return p


def main():
    load_config()
    if os.environ.get("TLDR_MUTE") == "1":
        return
    try:
        hook = json.load(sys.stdin)
    except Exception:
        hook = {}
    if hook.get("stop_hook_active"):
        return
    text = hook.get("last_assistant_message") or ""
    transcript = hook.get("transcript_path")
    tldr = extract_tldr(text) if text else None
    # The transcript can lag the Stop event slightly; retry briefly.
    for _ in range(5):
        if tldr or not transcript or not os.path.exists(transcript):
            break
        tldr = extract_tldr(last_assistant_text(transcript))
        if not tldr:
            time.sleep(0.4)
    if not tldr:
        return
    digest = hashlib.sha1(tldr.encode()).hexdigest()
    try:
        if open(LASTFILE).read().strip() == digest:
            return
    except Exception:
        pass
    open(LASTFILE, "w").write(digest)
    speak(tldr)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--say":
        load_config()
        speak(" ".join(sys.argv[2:]) or "Testing the summary voice.").wait()
    else:
        try:
            main()
        except Exception as e:
            log(f"error: {e!r}")
