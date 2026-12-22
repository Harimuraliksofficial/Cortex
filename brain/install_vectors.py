"""Fetch only public, hash-pinned model files. Inference runs offline."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

ROOT = Path.home() / ".cortex" / "potion-8m"
URL = "https://huggingface.co/minishlab/potion-base-8M/resolve/bf8b056651a2c21b8d2565580b8569da283cab23/"
FILES = {
    "model.safetensors": "f65d0f325faadc1e121c319e2faa41170d3fa07d8c89abd48ca5358d9a223de2",
    "tokenizer.json": "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50",
}


def main():
    ROOT.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=ROOT) as temp:
        for name, digest in FILES.items():
            dest = ROOT / name
            if dest.is_file() and sha256(dest.read_bytes()).hexdigest() == digest:
                continue
            with urlopen(URL + name, timeout=60) as response:
                data = response.read()
            if sha256(data).hexdigest() != digest:
                raise RuntimeError(f"Unexpected digest for {name}")
            staged = Path(temp) / name
            staged.write_bytes(data)
            staged.replace(dest)


if __name__ == "__main__":
    main()
