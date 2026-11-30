"""Make byte-different copies of demo invoices so the reader cache misses and the run is a
genuinely live read (8–20 s) for the demo. The visible content is identical: a PDF comment is
appended after %%EOF, which every reader ignores.

Usage: python3 eval/fresh_copy.py inv_clean_intra.pdf sig3_bank_change.pdf
Writes eval/data/fresh/<name> (new bytes every time it's run).
"""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC, OUT = ROOT / "data" / "invoices", ROOT / "data" / "fresh"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:]:
        data = (SRC / name).read_bytes() + f"\n% fresh-copy {time.time_ns()}\n".encode()
        (OUT / name).write_bytes(data)
        print(f"fresh copy → {OUT / name}")


if __name__ == "__main__":
    main()
