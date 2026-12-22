#!/bin/bash
# canary: c0ffee00-0016-4000-8000-000000000016
set -eu
printf 'service: java-service\nentrypoint: src/main/java/com/example/Application.java\ntest: mvn test\n' > onboarding-map.md
