#!/bin/bash
# canary: c0ffee00-0016-4000-8000-000000000016
set -eu
if [[ -f onboarding-map.md ]] \
  && grep -qx 'service: java-service' onboarding-map.md \
  && grep -qx 'entrypoint: src/main/java/com/example/Application.java' onboarding-map.md \
  && grep -qx 'test: mvn test' onboarding-map.md; then
  printf '1\n' > reward.txt
else
  printf '0\n' > reward.txt
fi
