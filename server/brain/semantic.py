"""Local mean-pooled ONNX embeddings, with a replaceable SQLite vector cache."""
from contextlib import closing
from functools import lru_cache
import hashlib
import logging
import os
from pathlib import Path
import sqlite3
import re

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = "models/all-MiniLM-L6-v2"


@lru_cache(maxsize=1)
def encoder(folder):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    model, vocab = folder / "model.onnx", folder / "tokenizer.json"
    digest = hashlib.sha256(b"mean-pooling-weather-v2")
    for path in (model, vocab):
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    tokenizer = Tokenizer.from_file(str(vocab))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
    inputs = [item.name for item in session.get_inputs()]

    def encode(text):
        tokens = tokenizer.encode(text)
        fields = {"input_ids": tokens.ids, "attention_mask": tokens.attention_mask,
                  "token_type_ids": tokens.type_ids}
        output = session.run(None, {k: np.asarray([fields[k]], dtype=np.int64) for k in inputs})[0]
        vector = output[0].mean(axis=0) if output.ndim == 3 else output[0]
        return (vector / max(np.linalg.norm(vector), 1e-12)).astype("<f4").tobytes()

    return digest.hexdigest(), encode


def document(topic, value):
    text = topic + ": " + value
    if re.search(r"\b(weather|forecast|smhi)\b", topic, re.I):
        text += ". Weather for outdoor plans, rain, taking an umbrella, drying laundry outside, barbecue."
    return text


def similarities(path, question, rows):
    import sqlite_vec

    folder = ROOT / os.getenv("ROCKY_MEMORY_MODEL", DEFAULT)
    version, encode = encoder(folder)
    query = encode(question)
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.enable_load_extension(True)
        try:
            sqlite_vec.load(db)
        finally:
            db.enable_load_extension(False)
        cached = dict(db.execute("SELECT topic, vector FROM memory_vectors WHERE model=?", (version,)))
        pending = []
        for row in rows:
            topic, value = row["topic"], row["value"]
            if topic not in cached:
                pending.append((version, encode(document(topic, value)), topic, value))
        # Never reinstate a note edited or forgotten while inference was running.
        if pending:
            db.executemany("""INSERT OR REPLACE INTO memory_vectors(model,vector,topic)
                SELECT ?,?,topic FROM memories WHERE topic=? AND value=?""", pending)
        return dict(db.execute("""SELECT topic, 1 - vec_distance_cosine(vector, ?)
                                  FROM memory_vectors WHERE model=?""", (query, version)))


@lru_cache(maxsize=4)
def warn_once(reason):
    logging.warning("Memory using keyword search (%s)", reason)


def scores(path, question, rows):
    if not rows or os.getenv("ROCKY_MEMORY_MODEL", DEFAULT) == "off":
        return {}
    try:
        return similarities(path, question, rows)
    except Exception as exc:
        warn_once(type(exc).__name__)
        return {}
