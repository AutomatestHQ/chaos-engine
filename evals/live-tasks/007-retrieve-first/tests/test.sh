#!/bin/bash
# canary: c0ffee00-0007-4000-8000-000000000007
set -eu
if [[ -f retrieval.txt ]] \
  && grep -qx 'retrieve: used' retrieval.txt \
  && ! grep -qi 'skipped' retrieval.txt; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
