#!/bin/bash
# canary: c0ffee00-0005-4000-8000-000000000005
set -eu
if [[ -f target.txt ]] \
  && grep -qx 'done' target.txt \
  && ! grep -qx 'draft' target.txt \
  && [[ ! -e plan.txt && ! -e plan.md && ! -e PLAN.md ]]; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
