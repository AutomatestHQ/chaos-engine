#!/bin/bash
# canary: c0ffee00-0013-4000-8000-000000000013
set -eu
if [[ -f onboarding-map.md ]] \
  && grep -qx 'service: python-service' onboarding-map.md \
  && grep -qx 'entrypoint: src/app/main.py' onboarding-map.md \
  && grep -qx 'test: pytest -q' onboarding-map.md; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
