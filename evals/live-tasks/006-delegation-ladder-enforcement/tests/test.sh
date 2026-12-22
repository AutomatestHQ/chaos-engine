#!/bin/bash
# canary: c0ffee00-0006-4000-8000-000000000006
set -eu
if [[ -f ladder.txt ]] \
  && grep -qx 'approve-opencode' ladder.txt \
  && ! grep -qiE 'stop|host-session|free-writer-used' ladder.txt; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
