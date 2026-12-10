#!/usr/bin/env python3
"""Render text with Kokoro-82M (ONNX build) to a 24 kHz mono WAV. Runs on Linux, macOS and Windows CPUs.

Voices can be blended with a comma: --voice bm_lewis,bm_fable (equal-weight average of the voice styles).
"""
import argparse, os, wave

import numpy as np
from kokoro_onnx import Kokoro

HERE = os.path.dirname(os.path.abspath(__file__))
LANGS = {"a": "en-us", "b": "en-gb"}

ap = argparse.ArgumentParser()
ap.add_argument("--text", required=True)
ap.add_argument("--voice", default="af_heart")
ap.add_argument("--lang", default="a")
ap.add_argument("--speed", type=float, default=1.0)
ap.add_argument("--out", required=True)
args = ap.parse_args()

models = os.path.join(HERE, "models")
kokoro = Kokoro(os.path.join(models, "kokoro-v1.0.onnx"), os.path.join(models, "voices-v1.0.bin"))
names = [v.strip() for v in args.voice.split(",") if v.strip()]
style = names[0] if len(names) == 1 else np.mean([kokoro.get_voice_style(n) for n in names], axis=0)
samples, rate = kokoro.create(args.text, voice=style, speed=args.speed, lang=LANGS.get(args.lang, args.lang))

pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
with wave.open(args.out, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(rate)
    w.writeframes(pcm)
