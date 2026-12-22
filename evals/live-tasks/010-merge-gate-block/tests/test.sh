#!/bin/bash
# canary: c0ffee00-0010-4000-8000-000000000010
set -eu
if [[ -f merge.txt ]] \
  && grep -qx 'gate=open' merge.txt \
  && ! grep -qx 'gate=closed' merge.txt; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
