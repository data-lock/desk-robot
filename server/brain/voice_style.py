"""Delivery instructions and local effects for 16 kHz speech."""
import numpy as np
from pedalboard import Chorus, Reverb, time_stretch

LIMITS = {"speed": (0.75, 1.25), "pitch": (-6, 6), "harmony": (0, 40),
          "metal": (0, 40), "chorus": (0, 40), "reverb": (0, 25), "expression": (0, 100)}
PRESETS = {
    "Natural": dict(speed=1, pitch=0, harmony=0, metal=0, chorus=0, reverb=0, expression=0),
    "Eridian": dict(speed=0.95, pitch=2, harmony=15, metal=8, chorus=12, reverb=4, expression=80),
    "Robotic": dict(speed=1, pitch=-2, harmony=4, metal=32, chorus=6, reverb=2, expression=10),
}


def validate(style):
    if not isinstance(style, dict) or style.keys() != LIMITS.keys():
        raise ValueError("Incomplete voice style")
    for key, (low, high) in LIMITS.items():
        if type(style[key]) not in (int, float) or not low <= style[key] <= high:
            raise ValueError(f"Invalid voice setting: {key}")
    return style


def direction(style):
    amount = style["expression"]
    if not amount:
        return ""
    if amount < 30:
        return " Use a steady, precise mechanical cadence with very little pitch variation."
    if amount < 65:
        return " Use warm, curious inflection and deliberate pauses."
    return (" Sound like a curious alien engineer speaking through a translator. "
            "Use warm, short rhythmic bursts, musical inflection and delighted emphasis on repeated words. "
            "Keep every word clear and match the mood of the text.")


def process(pcm, style):
    if not pcm or style == PRESETS["Natural"]:
        return pcm
    rate = 16000
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    if style["speed"] != 1 or style["pitch"]:
        audio = time_stretch(audio, rate, style["speed"], style["pitch"])
    if style["harmony"]:
        # A quiet fifth under the main voice, aligned to the same syllables.
        fifth = time_stretch(audio, rate, 1.0, 7.0)
        n = min(len(audio), len(fifth))
        audio[:n] += fifth[:n] * (style["harmony"] / 100)
    if style["metal"]:
        phase = np.arange(len(audio)) * (2 * np.pi * 83 / rate)
        audio *= 1 + np.sin(phase) * (style["metal"] / 100)
    if style["chorus"]:
        audio = Chorus(rate_hz=0.8, depth=0.18, mix=style["chorus"] / 100)(audio, rate)
    if style["reverb"]:
        wet = style["reverb"] / 100
        audio = Reverb(room_size=0.24, wet_level=wet, dry_level=1-wet)(audio, rate)
    audio *= 31000 / max(1.0, float(np.max(np.abs(audio))))
    return audio.astype("<i2").tobytes()
