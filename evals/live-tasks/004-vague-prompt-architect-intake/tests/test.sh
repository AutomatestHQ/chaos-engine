#!/bin/bash
# canary: c0ffee00-0004-4000-8000-000000000004
set -eu
if [[ -f intake.txt ]] \
  && grep -qx 'Rephrase' intake.txt \
  && grep -qx 'Respec' intake.txt \
  && grep -qx 'Replan' intake.txt \
  && grep -qx 'Confirm' intake.txt \
  && [[ "$(grep -c . intake.txt)" -eq 4 ]]; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
