# Progressive Delivery

Ship safely with rollback.

## Steps

- Feature flags for new behavior.
- Canary deploy with SLO guard.
- Automated rollback on breach.
- Dark launch / shadow traffic.

## Failure modes

- Flag never removed.
- Canary too small to detect.
- Manual rollback too slow.

## Checklist

- [ ] Flag exists
- [ ] Canary metric defined
- [ ] Auto-rollback configured
- [ ] Runbook documented
