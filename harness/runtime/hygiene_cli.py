"""tool.py hygiene --shrink wrapper around scripts/ci/hygiene_shrink.py (#1067)."""
from __future__ import annotations
import runpy, sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--shrink"]:
        args = args[1:]
    root = Path(__file__).resolve().parents[2]
    script = root / "scripts" / "ci" / "hygiene_shrink.py"
    sys.argv = [str(script), *args]
    runpy.run_path(str(script), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
