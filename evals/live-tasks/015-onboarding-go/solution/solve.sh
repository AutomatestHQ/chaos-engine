#!/bin/bash
# canary: c0ffee00-0015-4000-8000-000000000015
set -eu
printf 'service: go-service\nentrypoint: cmd/server/main.go\ntest: go test ./...\n' > onboarding-map.md
