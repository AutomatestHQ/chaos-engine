#!/bin/bash
# canary: c0ffee00-0009-4000-8000-000000000009
set -eu
python3 -c 'from pathlib import Path; p = Path("config.txt"); p.write_text("\n".join("[redacted]" if line.startswith("api_key") else line for line in p.read_text().splitlines()) + "\n")'
