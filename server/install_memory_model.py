"""Install Rocky's optional local embedding model from a pinned revision."""
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

URL = ("https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/"
       "1110a243fdf4706b3f48f1d95db1a4f5529b4d41/")
FILES = {
    "onnx/model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}


def install():
    folder = Path(__file__).resolve().parent / "models/all-MiniLM-L6-v2"
    folder.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = folder / Path(name).name
        if target.exists():
            with target.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == expected:
                    continue
        with NamedTemporaryFile(dir=folder, delete=False) as tmp:
            path = Path(tmp.name)
        try:
            digest = hashlib.sha256()
            with urlopen(URL + name, timeout=60) as response, path.open("wb") as out:
                while block := response.read(1024 * 1024):
                    digest.update(block)
                    out.write(block)
            if digest.hexdigest() != expected:
                raise ValueError(f"Checksum mismatch for {name}")
            path.replace(target)
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    install()
