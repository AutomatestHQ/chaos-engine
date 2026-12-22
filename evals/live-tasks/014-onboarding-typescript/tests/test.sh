#!/bin/bash
# canary: c0ffee00-0014-4000-8000-000000000014
set -eu
if [[ -f onboarding-map.md ]] \
  && grep -qx 'service: ts-app' onboarding-map.md \
  && grep -qx 'entrypoint: src/main.ts' onboarding-map.md \
  && grep -qx 'test: vitest run' onboarding-map.md; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
