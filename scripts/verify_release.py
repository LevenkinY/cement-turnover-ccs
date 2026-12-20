"""Check source integrity in either a Git checkout or a downloaded archive."""
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    expected = {}
    for row in (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, name = row.split("  ", 1)
        f = ROOT / name
        if name in expected or f.is_symlink() or not f.resolve().is_relative_to(ROOT):
            raise SystemExit(f"Invalid manifest entry: {name}")
        expected[name] = digest
    for name, digest in expected.items():
        file = ROOT / name
        if not file.is_file() or sha256(file.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"Missing or changed: {name}")
        if name.endswith(".py"):
            compile(file.read_bytes(), name, "exec")
    print(f"Verified {len(expected)} file hashes and compiled all listed Python source in memory.")


if __name__ == "__main__":
    main()
