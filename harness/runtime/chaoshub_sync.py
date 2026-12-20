#!/usr/bin/env python3
"""Opt-in detached HMAC v3 ChaosHub FinOps syncer (#1088). Pure stdlib."""
from __future__ import annotations

import argparse, errno, hashlib, hmac, json, math, os, secrets, stat, subprocess, sys, time  # nosec B404
from collections.abc import Callable
from pathlib import Path

try:
    from runtime import atomic_io
except ImportError:
    import atomic_io  # type: ignore[no-redef]

LEASE_TTL_SECONDS, MAX_BATCH_ROWS, SYNC_PATH = 120, 500, "/api/v1/finops/sync"
MAX_TOKEN_BYTES, MAX_RESPONSE_BYTES, MAX_NONCE_CACHE = 65_536, 1_048_576, 4096
_LEASE_TOKENS: dict[str, str] = {}
URL_ENV, TOKEN_FILE_ENV, ALLOW_LOOPBACK_ENV = "CHAOSHUB_URL", "CHAOSHUB_TOKEN_FILE", "CHAOSHUB_ALLOW_LOOPBACK_HTTP"
_sp = lambda p, n: (Path(p) if p is not None else Path.cwd()) / ".chaos-engine-state" / n
_lease_path, _dirty_path, _envelopes_path = (lambda p: _sp(p, "sync.lease")), (lambda p: _sp(p, "sync_dirty")), (lambda p: _sp(p, "chaoshub-envelopes.json"))


def _validate_sync_url(raw: str) -> str:
    from urllib.parse import urlsplit
    base, u = raw.strip().rstrip("/"), urlsplit(raw.strip().rstrip("/"))
    if u.username or u.password: raise ValueError("credentials in URL forbidden")
    if u.scheme == "https" or (u.scheme == "http" and os.environ.get(ALLOW_LOOPBACK_ENV) == "1" and u.hostname in {"127.0.0.1", "localhost", "::1"}): return base
    raise ValueError("CHAOSHUB_URL requires https:// (or loopback opt-in)")


def _keyring_tok() -> str:
    cmds = (("secret-tool", "lookup", "service", "chaoshub", "account", "token") if sys.platform.startswith("linux") else ("security", "find-generic-password", "-s", "chaoshub", "-a", "token", "-w") if sys.platform == "darwin" else ())
    if not cmds: return ""
    try: r = subprocess.run(cmds, capture_output=True, text=True, timeout=2, check=False)  # nosec B603
    except (OSError, subprocess.SubprocessError): return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def load_auth_token(*, token_file: str | Path | None = None, use_keyring: bool = True) -> str:
    exp = token_file or os.environ.get(TOKEN_FILE_ENV, "").strip()
    if use_keyring and not exp and (kr := _keyring_tok()): return kr
    p = Path(exp or "~/.config/chaos-engine/chaoshub.token").expanduser()
    if p.name.casefold() == "config.json": raise PermissionError("config.json forbidden")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    before: os.stat_result | None = None
    if nofollow == 0:
        before = os.lstat(p)
        if stat.S_ISLNK(before.st_mode) or not stat.S_ISREG(before.st_mode):
            raise PermissionError("token file must be regular 0600")
    try:
        fd = os.open(str(p), os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise PermissionError("token file must be regular 0600") from exc
        raise
    try:
        st = os.fstat(fd)
        if (before is not None and not os.path.samestat(before, st)) or not stat.S_ISREG(st.st_mode) or (os.name == "posix" and ((st.st_mode & 0o077) or st.st_uid != os.getuid())):
            raise PermissionError("token file must be regular 0600")
        chunks: list[bytes] = []
        total = 0
        want = MAX_TOKEN_BYTES + 1
        while total < want:
            buf = os.read(fd, min(65536, want - total))
            if not buf: break
            chunks.append(buf); total += len(buf)
        data = b"".join(chunks)
    finally:
        os.close(fd)
    if len(data) > MAX_TOKEN_BYTES: raise ValueError("token file too large")
    if not (tok := data.decode("utf-8").strip()): raise ValueError("empty token")
    return tok


def _sig(secret: str, method: str, path: str, ts: str, nn: str, body: bytes) -> str:
    return hmac.new(secret.encode(), f"v3\n{method.upper()}\n{path}\n{ts}\n{nn}\n{hashlib.sha256(body).hexdigest()}".encode(), hashlib.sha256).hexdigest()


def sign_request_v3(secret: str, *, method: str, path: str, body: bytes, timestamp: str | None = None, nonce: str | None = None) -> dict[str, str]:
    ts, nn = (str(int(time.time())) if timestamp is None else str(timestamp)), (secrets.token_hex(16) if nonce is None else str(nonce))
    return {"X-ChaosHub-Sig-Version": "v3", "X-ChaosHub-Timestamp": ts, "X-ChaosHub-Nonce": nn, "X-ChaosHub-Signature": _sig(secret, method, path, ts, nn, body)}


def verify_request_v3(
    secret: str, headers: dict[str, str], *, method: str, path: str, body: bytes,
    max_skew_seconds: int = 300, now: float | None = None,
    seen_nonce: Callable[[str], bool] | None = None,
    nonce_cache: dict[str, float] | None = None,
) -> bool:
    hl = {str(k).lower(): v for k, v in headers.items()}
    ts, nn, sig = hl.get("x-chaoshub-timestamp", ""), hl.get("x-chaoshub-nonce", ""), hl.get("x-chaoshub-signature", "")
    if hl.get("x-chaoshub-sig-version") != "v3" or not all(isinstance(x, str) and x for x in (method, path, ts, nn, sig)):
        return False
    if any("\r" in x or "\n" in x for x in (method, path, ts, nn)):
        return False
    try:
        ts_val = float(ts)
        now_val = float(time.time() if now is None else now)
        if not (math.isfinite(ts_val) and math.isfinite(now_val)) or abs(now_val - ts_val) > max_skew_seconds:
            return False
    except (ValueError, TypeError):
        return False
    try:
        expected = _sig(secret, method, path, ts, nn, body).encode("utf-8")
        sig_b = sig.encode("utf-8")
    except UnicodeEncodeError:
        return False
    if not hmac.compare_digest(expected, sig_b):
        return False
    if nonce_cache is not None:
        cutoff = now_val - max_skew_seconds
        for k in [k for k, t in nonce_cache.items() if t < cutoff]:
            nonce_cache.pop(k, None)
        if nn in nonce_cache:
            return False
        while len(nonce_cache) >= MAX_NONCE_CACHE:
            nonce_cache.pop(next(iter(nonce_cache)))
        nonce_cache[nn] = now_val
    if seen_nonce is not None and seen_nonce(nn):
        return False
    return True


def acquire_lease(project: Path | None = None, *, ttl_seconds: int = LEASE_TTL_SECONDS, now: float | None = None, owner_token: str | None = None) -> bool:
    lp, cur = _lease_path(project), (time.time() if now is None else float(now))
    tok = owner_token or f"{os.getpid()}:{secrets.token_hex(16)}"
    lp.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps({"pid": os.getpid(), "token": tok, "expires_at": cur + ttl_seconds}).encode("utf-8")
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
    with atomic_io.file_lock(lp):
        for _ in range(2):
            try:
                fd = os.open(str(lp), flags, 0o600)
                try:
                    view = memoryview(data)
                    written = 0
                    while written < len(data):
                        written += os.write(fd, view[written:])
                    os.fsync(fd)
                finally:
                    os.close(fd)
                _LEASE_TOKENS[str(lp.resolve())] = tok
                return True
            except FileExistsError:
                try: exp = float(json.loads(atomic_io.read_regular_file(lp, limit=4096).decode("utf-8")).get("expires_at", 0.0))
                except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError, AttributeError): exp = 0.0
                if cur < exp: return False
                lp.unlink(missing_ok=True)
    return False


def _release_lease(project: Path | None = None, owner_token: str | None = None) -> None:
    lp = _lease_path(project)
    key = str(lp.resolve())
    expected = owner_token if owner_token is not None else _LEASE_TOKENS.get(key)
    if not expected:
        return
    with atomic_io.file_lock(lp):
        try:
            doc = json.loads(atomic_io.read_regular_file(lp, limit=4096).decode("utf-8"))
        except FileNotFoundError:
            if _LEASE_TOKENS.get(key) == expected: _LEASE_TOKENS.pop(key, None)
            return
        except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return
        cur_tok = doc.get("token") if isinstance(doc, dict) else None
        if isinstance(cur_tok, str) and hmac.compare_digest(cur_tok.encode("utf-8"), expected.encode("utf-8")):
            lp.unlink(missing_ok=True)
            if _LEASE_TOKENS.get(key) == expected: _LEASE_TOKENS.pop(key, None)


def _write_0600_json(path: Path, payload: dict[str, object]) -> None:
    atomic_io.atomic_write_json(path, payload, sort_keys=True)


def load_cached_envelopes(project: Path | None = None) -> dict[str, object]:
    try: ep = _envelopes_path(project); return d if ep.is_file() and isinstance((d := json.loads(ep.read_text(encoding="utf-8"))), dict) else {}
    except (OSError, json.JSONDecodeError): return {}


def request_sync(project: Path | None = None, *, spawn=None) -> dict[str, object]:
    if not os.environ.get(URL_ENV, "").strip(): return {"ok": True, "skipped": "unconfigured"}
    proj, dp = (Path(project) if project is not None else Path.cwd()), _dirty_path(project)
    dp.parent.mkdir(parents=True, exist_ok=True); dp.write_text(f"{time.time()}\n", encoding="utf-8")
    tok = f"{os.getpid()}:{secrets.token_hex(16)}"
    if not acquire_lease(proj, owner_token=tok): return {"ok": True, "skipped": "lease_active", "dirty": True}
    kw: dict[str, object] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt": kw["creationflags"] = int(getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)) | int(getattr(subprocess, "DETACHED_PROCESS", 0x00000008))
    else: kw["start_new_session"] = True
    try: proc = (spawn or subprocess.Popen)([sys.executable, str(Path(__file__).resolve()), "worker", "--project", str(proj), "--lease-token", tok], **kw)  # nosec B603
    except OSError as e: _release_lease(proj, owner_token=tok); return {"ok": False, "error": str(e)}
    return {"ok": True, "spawned": True, "pid": getattr(proc, "pid", None)}


def run_sync_worker(project: Path | None = None, *, token_file: str | Path | None = None, use_keyring: bool = True, timeout: float = 10.0, lease_token: str | None = None) -> dict[str, object]:
    if not (raw_url := os.environ.get(URL_ENV, "").strip()): return {"ok": True, "skipped": "unconfigured"}
    proj = Path(project) if project is not None else Path.cwd()
    try:
        try: import runtime.session_token_usage as stu
        except ImportError: import session_token_usage as stu  # type: ignore[no-redef]
        base, tok, batch = _validate_sync_url(raw_url), load_auth_token(token_file=token_file, use_keyring=use_keyring), stu.unsynced_ledgers(proj, limit=MAX_BATCH_ROWS)
        if not batch: _dirty_path(proj).unlink(missing_ok=True); return {"ok": True, "synced": 0}
        body = json.dumps({"schemaVersion": 2, "batch": batch}, separators=(",", ":"), sort_keys=True).encode()
        hdrs = {"Content-Type": "application/json", **sign_request_v3(tok, method="POST", path=SYNC_PATH, body=body)}
        from urllib.error import HTTPError, URLError
        from urllib.request import HTTPRedirectHandler, Request, build_opener
        class _NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                raise HTTPError(req.full_url, code, f"redirect disabled: {msg}", headers, fp)
        opener = build_opener(_NoRedirect())
        try:
            with opener.open(Request(f"{base}{SYNC_PATH}", data=body, headers=hdrs, method="POST"), timeout=timeout) as r:  # nosec B310
                status = int(getattr(r, "status", 200))
                raw_bytes = r.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as e:
            err = str(e); e.close(); return {"ok": False, "error": err}
        except (URLError, TimeoutError, OSError) as e: return {"ok": False, "error": str(e)}
        if len(raw_bytes) > MAX_RESPONSE_BYTES: return {"ok": False, "error": "response_too_large"}
        if status != 200: return {"ok": False, "status": status}
        raw = raw_bytes.decode("utf-8", errors="replace")
        try: d = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError: return {"ok": False, "error": "invalid_json"}
        ack = d.get("acked") if isinstance(d, dict) and isinstance(d.get("acked"), dict) else {}
        for row in batch: stu.mark_synced(str(row["sessionId"]), int(ack.get(str(row["sessionId"]), row["rev"])), project=proj)
        if isinstance(d, dict) and ("admin_budgets" in d or "envelopes" in d): _write_0600_json(_envelopes_path(proj), {"admin_budgets": d.get("admin_budgets") or {}, "envelopes": d.get("envelopes") or {}, "updated_at": time.time()})
        if not stu.unsynced_ledgers(proj, limit=1): _dirty_path(proj).unlink(missing_ok=True)
        return {"ok": True, "synced": len(batch)}
    finally: _release_lease(proj, owner_token=lease_token)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(); sub = p.add_subparsers(dest="cmd", required=True)
    req_p = sub.add_parser("request"); req_p.add_argument("--project", type=Path, default=None)
    wrk_p = sub.add_parser("worker"); wrk_p.add_argument("--project", type=Path, default=None); wrk_p.add_argument("--lease-token", default=None)
    a = p.parse_args(argv); r = request_sync(a.project) if a.cmd == "request" else run_sync_worker(a.project, lease_token=a.lease_token)
    print(json.dumps(r, sort_keys=True)); return 0 if r.get("ok") else 1


if __name__ == "__main__": raise SystemExit(main())
