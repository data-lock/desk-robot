"""Play one mono PCM clip against the current Windows device list."""
import os
import sys

import sounddevice as sd


if __name__ == "__main__":
    pcm = sys.stdin.buffer.read()
    try:
        stream = sd.RawOutputStream(device=os.getenv("ROCKY_OUTPUT_DEVICE"),
                                    samplerate=int(sys.argv[1]), channels=1, dtype="int16")
    except (sd.PortAudioError, ValueError) as error:
        print(f"Audio device unavailable: {error}", file=sys.stderr)
        sys.exit(2)  # Only retry before any audio has played.
    with stream:
        stream.write(pcm)
