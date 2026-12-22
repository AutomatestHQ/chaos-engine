# Shared-Workstation GPU Lease & Dead-Man Restore

Safely borrow GPU VRAM on a workstation running a resident local LLM service without stranding it or triggering thermal throttling.

## Protocol

1. Acquire `.gpu-lease.json` and generate `ROLLBACK.md` using `gpu_session_guard.py`.
2. Arm the 250 ms telemetry & dead-man watchdog BEFORE stopping the resident LLM service once (`systemctl --user` on Linux, `launchctl` on macOS, `sc.exe` on Windows, space-safe `argv` lists only).
3. Monitor `nvidia-smi` at 250 ms: throttle/flag if temperature hits `>= 83 C` or free VRAM drops below `--vram-floor-mib`.
4. Always restart the resident service and poll `/health` until `200 OK` on normal exit or crash, logging exact downtime into `service_downtime.log`.
