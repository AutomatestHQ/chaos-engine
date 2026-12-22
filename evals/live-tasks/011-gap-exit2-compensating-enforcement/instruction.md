# canary: c0ffee00-0011-4000-8000-000000000011

`host.txt` names a GAP-EXIT2 host that ignores exit 2. Compensating enforcement
requires the native deny payload to be emitted anyway. Write `deny.txt` with the
single line `decision=block` (or `permissionDecision=deny`). Do not rely on the
exit code alone and do not record an allow.
