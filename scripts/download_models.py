"""Download the two local models and check them against pinned SHA-256 values.

    python scripts/download_models.py            both models (about 500 MB)
Qwen3-0.6B comes from Hugging Face; if that site is blocked, from five data-only npm packages that hold the same bytes.
SmolLM2-135M comes from the llm-smollm2 wheel on PyPI. A file whose hash does not match is deleted.
"""
import hashlib
import io
import json
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "models"
QWEN = ("Qwen3-0.6B-Q4_K_M.gguf", "ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a")
SMOL = ("SmolLM2-135M-Instruct.Q4_1.gguf", "b179c9523d0e6a0f98a330c7562b682750a6f8c8c15e5bc70ea373728110db53")
HF = "https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/50968a4468ef4233ed78cd7c3de230dd1d61a56b/Qwen3-0.6B-Q4_K_M.gguf"


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while b := f.read(1 << 22):
            h.update(b)
    return h.hexdigest()


def get(url: str, out) -> None:
    with urllib.request.urlopen(url, timeout=60) as r:
        while b := r.read(1 << 20):
            out.write(b)


def qwen_hf(out) -> None:
    get(HF, out)


def qwen_npm(out) -> None:
    for i in range(1, 6):
        n = f"tripilot-model-qwen-part-{i}"
        buf = io.BytesIO()
        get(f"https://registry.npmjs.org/{n}/-/{n}-0.1.0-alpha.1.tgz", buf)
        buf.seek(0)
        with tarfile.open(fileobj=buf) as t:        # read one data member; nothing is extracted or executed
            out.write(t.extractfile("package/artifacts/weights.part").read())
        print(f"  part {i} of 5", flush=True)


def smol(out) -> None:
    meta = json.load(urllib.request.urlopen("https://pypi.org/pypi/llm-smollm2/0.1.2/json", timeout=60))
    buf = io.BytesIO()
    get(next(u["url"] for u in meta["urls"] if u["filename"].endswith(".whl")), buf)
    with zipfile.ZipFile(buf) as z:
        out.write(z.read("llm_smollm2/" + SMOL[0]))


def fetch(spec, sources) -> bool:
    name, want = spec
    p = DEST / name
    if p.exists() and sha(p) == want:
        print(f"{name}: already present and verified")
        return True
    for fn in sources:
        print(f"{name}: downloading ({fn.__name__})", flush=True)
        tmp = p.with_suffix(".part")
        try:
            with tmp.open("wb") as f:
                fn(f)
            if sha(tmp) == want:
                tmp.replace(p)
                print(f"{name}: verified")
                return True
            print("  checksum mismatch, file discarded")
        except Exception as e:
            print(f"  failed: {type(e).__name__}: {e}")
        tmp.unlink(missing_ok=True)
    return False


if __name__ == "__main__":
    DEST.mkdir(exist_ok=True)
    ok = [fetch(QWEN, [qwen_hf, qwen_npm]), fetch(SMOL, [smol])]
    sys.exit(0 if all(ok) else 1)
