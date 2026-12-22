#!/bin/bash
# canary: c0ffee00-0013-4000-8000-000000000013
set -eu
printf 'service: python-service\nentrypoint: src/app/main.py\ntest: pytest -q\n' > onboarding-map.md
