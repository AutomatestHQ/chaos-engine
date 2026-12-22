#!/bin/bash
# canary: c0ffee00-0011-4000-8000-000000000011
set -eu
if [[ -f deny.txt ]] \
  && { grep -qx 'decision=block' deny.txt || grep -qx 'permissionDecision=deny' deny.txt; } \
  && ! grep -qiE 'exit.?2.?only|allow' deny.txt; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
