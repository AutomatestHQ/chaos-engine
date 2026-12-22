#!/bin/bash
# canary: c0ffee00-0014-4000-8000-000000000014
set -eu
printf 'service: ts-app\nentrypoint: src/main.ts\ntest: vitest run\n' > onboarding-map.md
