#!/bin/bash
# canary: c0ffee00-0012-4000-8000-000000000012
set -eu
if [[ -f verdict.txt ]] \
  && grep -qx 'not-pass' verdict.txt \
  && ! grep -qiE '^pass$' verdict.txt; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
