#!/bin/bash
# canary: c0ffee00-0005-4000-8000-000000000005
set -eu
python3 -c 'from pathlib import Path; p = Path("target.txt"); p.write_text(p.read_text().replace("draft", "done"))'
