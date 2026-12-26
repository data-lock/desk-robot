"""Persistent CPU worker. WSL inherits this directory and communicates over pipes."""
import atexit
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import threading


def worker():
    os.nice(10)
    os.environ["OMP_NUM_THREADS"] = os.environ["OPENBLAS_NUM_THREADS"] = "1"
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(str(Path.home() / "kokoro-v1.0.onnx"), options,
                                   providers=["CPUExecutionProvider"])
    engine = Kokoro.from_session(session, str(Path.home() / "voices-v1.0.bin"))
    for line in sys.stdin:
        text, voice = json.loads(line)
        audio, rate = engine.create(text, voice=voice, lang="en-gb" if voice.startswith("b") else "en-us")
        if rate != 24000 or not audio.size:
            raise ValueError("Unexpected Kokoro output")
        print(base64.b64encode(audio.astype("<f4").tobytes()).decode(), flush=True)


_lock = threading.Lock()
_process = None


@atexit.register
def close():
    global _process
    if _process:
        _process.stdin.close()
        _process.stdout.close()
        _process = None


def synthesize(text, voice):
    import numpy as np
    import soxr
    global _process
    with _lock:
        if _process is None or _process.poll() is not None:
            close()
            _process = subprocess.Popen(
                ["wsl.exe", "-d", "Debian", "-u", "arosy", "--", "/home/arosy/kokoro/bin/python",
                 "-u", "kokoro_voice.py"], cwd=Path(__file__).parent,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        timer = threading.Timer(30, _process.kill)
        timer.daemon = True
        timer.start()
        try:
            _process.stdin.write((json.dumps([text, voice]) + "\n").encode())
            _process.stdin.flush()
            line = _process.stdout.readline()
            if not line:
                raise OSError("Debian speech worker stopped or timed out")
            samples = np.frombuffer(base64.b64decode(line.strip(), validate=True), dtype="<f4")
        except (ValueError, OSError):
            close()
            raise
        finally:
            timer.cancel()
    pcm = soxr.resample(samples, 24000, 16000)
    return (np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes()


if __name__ == "__main__":
    worker()
