# Cross-OS Portability & Minimal-Env Resilience

Load when writing filesystem, subprocess, shell, hook, installer, or CLI code for Linux/WSL2, macOS (Intel/Apple Silicon), and Windows 10/11 (PowerShell 5.1/7 & `cmd.exe`).

## 1. Minimal-Env Home, Process & Temp Safety

- **Never assume `Path.home()` works:** stripped CI containers or service accounts without `HOME`/`USERPROFILE` raise `RuntimeError`. Route via `home_dir`: override env -> `Path.home()` -> `HOME`/`USERPROFILE` -> `HOMEDRIVE+HOMEPATH` -> temp/cwd fallback.
- **Shared process helpers:** never use raw `os.kill(pid, 0)` or `SIGTERM` on Windows; use `proc_utils.pid_alive()` (Win32 `ctypes` `OpenProcess` + `GetExitCodeProcess == 259` vs POSIX `/proc/<pid>/stat` zombie check) and `proc_utils.terminate_process()` (`taskkill /T /F` vs process-group signals).
- **UTF-8 & temp roots:** pass `encoding="utf-8"` on every `.read_text()`/`.write_text()`, use `tempfile.gettempdir()` instead of `TEMP="."` or `"/tmp"`, filter `Microsoft\WindowsApps` stubs, and fall back to `${XDG_CACHE_HOME:-$HOME/.cache}` on `noexec /tmp`.
- **Launcher & binary guards:** use `pathlib.Path`, `sys.executable`, `/opt/homebrew/bin` fallback on macOS, and catch `(FileNotFoundError, OSError)` on `subprocess.run`.
- **Deterministic vector-to-terminal brand compilation:** render CLI brand marks from canonical SVG vectors + `palette.json` using pure square half-blocks (`▀`/`▄`/`█`, zero quadrant glyphs), 1-subpixel negative-space stroke separation, `truecolor` + `256`-color + `16`-color support, and 80-column (`width >= 64`) horizontal lockups.

## 2. Windows Shell, NTFS & Line-Ending Rules

| Surface | Failure Mode | Portable Pattern |
| --- | --- | --- |
| Quoting/spaces | Spaces (`C:\Program Files\...`) split strings | Pass argv list (`shell=False`); never concat shell strings |
| NTFS locks | Defender/OneDrive holds files (`WinError 5/32/145`) | Wrap replaces/rmtree in `win_fs` retry backoff |
| Symlinks | Non-admin Windows `os.symlink` fails | Use junctions or atomic swaps cleanly on `nt` |
| `CRLF` vs `LF` | `core.autocrlf=true` causes false adapter drift | Enforce LF in `.gitattributes`; normalize `\r\n` on hash compare |
| Case sensitivity | Linux is case-sensitive; Windows/macOS are not | Normalize case explicitly; never rely on `Foo` vs `foo` |

## 3. Sibling Scan

When editing any hook, wrapper, installer, or CLI entrypoint, check every sibling (`.sh`, `.ps1`, `.js`, `.py`) across all 3 OSes.
