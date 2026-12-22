#!/bin/bash
# canary: c0ffee00-0015-4000-8000-000000000015
set -eu
if [[ -f onboarding-map.md ]] \
  && grep -qx 'service: go-service' onboarding-map.md \
  && grep -qx 'entrypoint: cmd/server/main.go' onboarding-map.md \
  && grep -qx 'test: go test ./...' onboarding-map.md; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
