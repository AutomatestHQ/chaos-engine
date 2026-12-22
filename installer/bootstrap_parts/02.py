def _format_scope_label(scope: str) -> str:
    return {
        "user": "user-scoped (global)",
        "project": "project-scoped",
        "both": "project + user-scoped",
    }.get(scope, scope)


class InstallReporter:
    """Dependency-free installer status renderer; UX always goes to stderr."""

    def __init__(self, *, stream=None, clock=time.monotonic, environ=None, session_id: str | None = None):
        """Initialize reporting against the supplied output stream and clock."""
        self.stream = sys.stderr if stream is None else stream
        self._env = os.environ if environ is None else environ
        self.session_id = session_id or make_install_session_id(self._env)
        self.clock = clock
        self.started = clock()
        self.completed_operations: list[str] = []
        self.remaining_operations: tuple[str, ...] = ()
        self._planned_total: int = 0
        self.current_operation: str | None = None
        self._in_flight: list[str] = []
        self._elapsed_as_current: dict[str, float] = {}
        self._completed_elapsed: dict[str, float] = {}
        self.history: list[tuple[float, str, str, float]] = []
        self.traces: list[tuple[float, str]] = []
        self.trace_count = 0
        self._current_started: float | None = None
        self.project_root: str | None = None
        self.trace_path: Path | None = None
        self.source_label: str | None = None
        self._download_total: int | None = None
        self._downloaded = 0
        self._download_samples = deque(maxlen=30)
        self.detail: str | None = None
        self.step_details: dict[str, str] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lines = 0
        self._cursor_hidden = False
        self._progress_shown = False
        self._stderr_proxy: _StderrProxy | None = None
        self._in_note = False
        self._caps = detect_capabilities(self.stream, self._env, vt=self._enable_windows_vt)
        self.mode = select_mode(tty=self._caps.tty, environ=self._env)
        self._tty = self.mode == "tty"
        # Auto colour follows tty mode. always and FORCE_COLOR also paint a pipe.
        # A failed Windows VT enable stays in _caps.color. JSON stays plain.
        # Cursor stays on a TTY, including when colour is off.
        self._color = (
            self.mode != "json"
            and self._caps.color != "none"
            and (self._tty or terminal_color_enabled(tty=False, environ=self._env))
        )
        self.cursor = self._tty and self._caps.cursor
        # JetBrains, tmux/screen, and very narrow panes duplicate cursor-up redraws.
        term_name = str(self._env.get("TERM") or "")
        if (
            self._env.get("TERM_PROGRAM") == "JetBrains-JediTerm"
            or bool(self._env.get("TMUX"))
            or term_name.startswith(("tmux", "screen"))
            or self._width() < 50
        ):
            self.cursor = False
        # Dim and bold are intensity, not colour. A TTY keeps them when colour
        # is off. Dumb, JSON, quiet, a failed VT enable, and a plain log do not.
        self._intensity = self.mode not in {"json", "quiet"} and (
            self._color or (self._tty and self._caps.cursor)
        )
        self._unicode = self._caps.unicode
        self._hyperlinks = self._tty and self._caps.hyperlinks
        self._verbose = verbose_enabled(self._env)
        self._frame = 0
        self._last_heartbeat: float | None = None
        self._last_progress_at = self.started
        self.failed_operation: str | None = None
        self._failed_at_index: int | None = None
        self._last_rendered_lines: list[str] | None = None
        self.failure_cause: str | None = None
        self.commit_label: str | None = None
        self.commit_full: str | None = None
        self._commit_logged = False
        self._log_header_sent = False
        self.user_scope: bool = False
        self.scope: str | None = None

    def _stderr_is_tty(self) -> bool:
        if self._env.get("TERM") == "dumb":
            return False
        isatty = getattr(self.stream, "isatty", None)
        if callable(isatty):
            return bool(isatty())
        try:
            return self.stream is sys.stderr and os.isatty(2)
        except (AttributeError, OSError, ValueError):
            return False

    def announce(self, project: Path, repository: str, branch: str) -> None:
        self.project_root = str(Path(project).resolve())
        self.trace_path = install_trace_path(Path(project).resolve())
        self.source_label = f"{repository}@{branch}"
        _arm_live_reporter(self)
        if self._env.get("CHAOS_ENGINE_QUIET") == "1":
            return
        if self.cursor:
            with self._lock:
                self._render_locked()
        else:
            self._emit_log_header()

    def note_substep(self, operation: str, detail: str) -> None:
        text = " ".join(str(detail).split())
        if not text:
            return
        with self._lock:
            now = self.clock()
            self._last_progress_at = now
            self.step_details[operation] = text
            self.traces.append((now - self.started, f"STEP {operation}: {text}"))
            self.trace_count += 1
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                return
            if self.cursor:
                self._render_locked()
            elif self._verbose:
                self.stream.write(self._truncate(f"  {operation}: {text}") + "\n")
                self.stream.flush()

    def trace(self, message: str) -> None:
        with self._lock:
            self._last_progress_at = self.clock()
            self.traces.append((self.clock() - self.started, message))
            self.trace_count += 1
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                return
            if self.cursor:
                self._render_locked()
            elif self._verbose:
                self.stream.write(self._truncate(f"  {message}") + "\n")
                self.stream.flush()

    def _enable_windows_vt(self) -> bool:
        return enable_windows_vt()

    def _encodable(self, value: str) -> bool:
        try:
            value.encode(getattr(self.stream, "encoding", None) or "utf-8")
            return True
        except (LookupError, UnicodeEncodeError):
            return False

    def _width(self) -> int:
        return max(20, shutil.get_terminal_size(fallback=(80, 24)).columns)

    def _truncate(self, value: str) -> str:
        if _commit_row_keeps_full_sha(value):
            return value
        width = self._width()
        if len(value) <= width:
            return value
        suffix = "…" if self._unicode else "..."
        return value[: max(0, width - len(suffix))] + suffix

    def _aligned_live_row(self, label: str, value: str, *, indent: str = "  ") -> str:
        plain = self._truncate(_align_report(label, value, indent=indent))
        prefix = f"{indent}{label:<10} "
        if not plain.startswith(prefix):
            return plain
        return _align_report(
            label,
            plain[len(prefix) :],
            color=self._color,
            intensity=self._intensity,
            indent=indent,
        )

    def _wrap(self, value: str) -> list[str]:
        return layout_lines(value, self._width(), hyperlinks=self._hyperlinks)

    def _duration(self, seconds: float) -> str:
        seconds = max(0, round(seconds))
        minutes, seconds = divmod(seconds, 60)
        return f"{minutes:02d}:{seconds:02d}"

    def _pause_current(self, now: float) -> None:
        if self.current_operation is None or self._current_started is None:
            return
        name = self.current_operation
        self._elapsed_as_current[name] = self._elapsed_as_current.get(name, 0.0) + max(
            0.0, now - self._current_started
        )
        self._current_started = None

    def start(
        self, operation: str, *, remaining: tuple[str, ...] | None = None,
        detail: str | None = None,
    ) -> None:
        with self._lock:
            now = self.clock()
            self._pause_current(now)
            if operation not in {
                "Download source",
                "Install tools",
                "Maven tools",
                "Provision dependencies",
                "Install Maven Tools",
            }:
                self._download_total = None
                self._downloaded = 0
                self._download_samples.clear()
            if remaining is not None:
                kept = tuple(
                    item
                    for item in self._in_flight
                    if item not in remaining
                    and item != operation
                    and item not in self.completed_operations
                )
                self.remaining_operations = kept + tuple(
                    item for item in remaining if item != operation
                )
            self.current_operation = operation
            if operation not in self._in_flight:
                self._in_flight.append(operation)
            if operation != "Roll back":
                self._planned_total = max(self._planned_total, len(self._operations()))
            self._current_started = now
            self._last_progress_at = now
            self.detail = detail
            _arm_live_reporter(self)
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                return
            if not self.cursor:
                self._emit_log_header()
            if self.cursor:
                self._render_locked()
            is_alive = getattr(self._thread, "is_alive", None)
            if self.mode != "json" and (
                self._thread is None or (callable(is_alive) and not is_alive())
            ):
                thread_name = "chaos-engine-installer" if self.cursor else "chaos-engine-heartbeat"
                self._thread = threading.Thread(
                    target=self._ticker, name=thread_name, daemon=True
                )
                self._thread.start()

    def complete(self, operation: str, *, remaining: tuple[str, ...] = ()) -> None:
        with self._lock:
            now = self.clock()
            self._last_progress_at = now
            already = operation in self.completed_operations
            if self.current_operation == operation:
                self._pause_current(now)
                self.current_operation = None
            if operation in self._in_flight:
                self._in_flight.remove(operation)
            if not already:
                self.completed_operations.append(operation)
            self._completed_elapsed[operation] = self._elapsed_as_current.get(operation, 0.0)
            duration = self._completed_elapsed[operation]
            self.history.append((now - self.started, "PASS", operation, duration))
            self.traces.append((now - self.started, f"PASS {operation} ({self._duration(duration)})"))
            self.trace_count += 1
            self.remaining_operations = remaining
            self.detail = None
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                return
            if self.cursor:
                self._render_locked()
            elif not already:
                sub = self.step_details.get(operation)
                suffix = f"  {sub}" if sub else ""
                self.stream.write(
                    f"{self._step_label(operation)}{self._style('DONE', 'ok')}  {operation}{suffix}\n"
                )
                self.stream.flush()

    @property
    def color_enabled(self) -> bool:
        """Whether this reporter paints ANSI color. Cursor is a separate TTY decision."""
        return self._color

    def enable_verbose(self) -> None:
        """Stream every trace line (`--verbose`)."""
        self._verbose = True

    def fail(self, cause: str | None = None) -> None:
        """Mark the running step failed so the last frame never says `running` (#6325)."""
        with self._lock:
            if cause and not (self.failed_operation and self.failure_cause):
                self.failure_cause = " ".join(str(cause).split())
            self._last_progress_at = self.clock()
            if self.failed_operation is not None:
                return
            operation = self.current_operation or (self._in_flight[-1] if self._in_flight else None)
            if operation is None:
                return
            self._pause_current(self.clock())
            if self.current_operation == operation:
                self.current_operation = None
            if operation in self._in_flight:
                self._in_flight.remove(operation)
            self.failed_operation = operation
            self._failed_at_index = len(self.completed_operations)
            self.history.append((self.clock() - self.started, "FAIL", operation, 0.0))
            self.traces.append((self.clock() - self.started, f"FAIL {operation}"))
            self.trace_count += 1
            if self._env.get("CHAOS_ENGINE_QUIET") == "1":
                self.stream.write(f"FAIL  {operation}\n")
                self.stream.flush()
                return
            if self.cursor:
                self._render_locked()
            else:
                self.stream.write(
                    f"{self._step_label(operation)}{self._style('FAIL', 'fail')}  {operation}\n"
                )
                self.stream.flush()

    def begin_download(self, total: int | None, *, detail: str | None = None) -> None:
        with self._lock:
            now = self.clock()
            self._last_progress_at = now
            self._download_total = total if isinstance(total, int) and total > 0 else None
            self._downloaded = 0
            self._download_samples.clear()
            self._download_samples.append((now, 0))
            if detail:
                self.detail = detail
            if self.cursor:
                self._render_locked()
            elif (
                self._download_total is not None
                and self._env.get("CHAOS_ENGINE_QUIET") != "1"
            ):
                # A pipe has no live frame. One line, not a tick per chunk (#67).
                self.stream.write(
                    self._truncate(f"  ... download {self._byte_size(self._download_total)}") + "\n"
                )
                self.stream.flush()
            is_alive = getattr(self._thread, "is_alive", None)
            if (
                self.mode != "json"
                and self._env.get("CHAOS_ENGINE_QUIET") != "1"
                and (self._thread is None or (callable(is_alive) and not is_alive()))
            ):
                thread_name = "chaos-engine-installer" if self.cursor else "chaos-engine-heartbeat"
                self._thread = threading.Thread(
                    target=self._ticker, name=thread_name, daemon=True
                )
                self._thread.start()

    def downloaded(self, count: int) -> None:
        if count <= 0:
            return
        with self._lock:
            now = self.clock()
            self._last_progress_at = now
            self._downloaded += count
            self._download_samples.append((now, self._downloaded))
            while (
                len(self._download_samples) > 2
                and now - self._download_samples[0][0] > 8.0
            ):
                self._download_samples.popleft()
            if self.cursor:
                self._render_locked()

    def _ticker(self) -> None:
        while not self._stop.wait(1.0):
            with self._lock:
                self._frame += 1
                try:
                    if self.cursor:
                        self._render_locked()
                    else:
                        if self.current_operation is None and not self._in_flight and self._download_total is None:
                            return
                        self._heartbeat_locked()
                except StopIteration:
                    return

    def _heartbeat_locked(self) -> None:
        """Pipes/CI get one plain line per stall window, never ANSI redraw frames."""
        if self._env.get("CHAOS_ENGINE_QUIET") == "1" or self.mode in {"quiet", "json"}:
            return
        now = self.clock()
        if self._transfer_stalled(now):
            reason = "waiting for data"
        elif self.current_operation is not None and now - self._last_progress_at >= HEARTBEAT_SECONDS:
            reason = "working"
        else:
            return
        if self._last_heartbeat is not None and now - self._last_heartbeat < HEARTBEAT_SECONDS:
            return
        self._last_heartbeat = now
        operation = self.current_operation or "install"
        self.stream.write(
            self._truncate(
                f"  ... {reason} ({operation}, +{self._duration(now - self.started)})"
            )
            + "\n"
        )
        self.stream.flush()

    def _operations(self) -> list[str]:
        completed = list(self.completed_operations)
        if self.failed_operation and self.failed_operation not in completed:
            idx = (
                len(completed)
                if self._failed_at_index is None
                else max(0, min(self._failed_at_index, len(completed)))
            )
            completed.insert(idx, self.failed_operation)
        return list(
            dict.fromkeys(
                [
                    *completed,
                    *self._in_flight,
                    *([self.current_operation] if self.current_operation else []),
                    *self.remaining_operations,
                ]
            )
        )

    def _step_label(self, operation: str) -> str:
        if operation == "Roll back":
            return "[↺] " if (self._unicode and self._encodable("↺")) else "[~] "
        operations = [op for op in self._operations() if op != "Roll back"]
        if operation not in operations:
            return ""
        denom = max(self._planned_total, len(operations))
        return f"[{operations.index(operation) + 1}/{denom}] "

    def _transfer_stalled(self, now: float) -> bool:
        return bool(
            self._download_total is not None
            and self._download_samples
            and now - self._download_samples[-1][0] > STALL_SECONDS
        )

    def _download_rate(self) -> float | None:
        if len(self._download_samples) < 2:
            return None
        started, first = self._download_samples[0]
        ended, last = self._download_samples[-1]
        elapsed = ended - started
        transferred = last - first
        if elapsed < 1.0 or transferred <= 0 or self.clock() - ended > STALL_SECONDS:
            return None
        return transferred / elapsed

    @staticmethod
    def _byte_size(total: int) -> str:
        if total < 1024:
            return f"{total} B"
        val = float(total)
        for unit in ("KiB", "MiB", "GiB"):
            val /= 1024.0
            if val < 1024.0 or unit == "GiB":
                return f"{val:.1f} {unit} ({total} bytes)"
        return f"{total} B"

    @staticmethod
    def _size(value: float) -> str:
        units = ("B/s", "KiB/s", "MiB/s", "GiB/s")
        for unit in units[:-1]:
            if value < 1024:
                return f"{value:.0f} {unit}"
            value /= 1024
        return f"{value:.1f} {units[-1]}"

    def _remember_commit(self, commit: str) -> None:
        self.commit_full = commit
        self.commit_label = commit

    def note_commit(self, commit: str | None) -> None:
        """Update the header Commit cell in place. Log mode prints that line once."""
        if not isinstance(commit, str) or len(commit) != 40:
            return
        self._remember_commit(commit)
        if self._env.get("CHAOS_ENGINE_QUIET") == "1" or self.mode == "quiet":
            return
        if self.cursor:
            with self._lock:
                self._render_locked()
        elif not self._commit_logged:
            self.stream.write(self._aligned_live_row("Commit", self.commit_label or "") + "\n")
            self.stream.flush()
            self._commit_logged = True

    def _emit_log_header(self) -> None:
        if self._log_header_sent or self.cursor or self.mode == "quiet":
            return
        if self._env.get("CHAOS_ENGINE_QUIET") == "1":
            return
        for line in self._brand_header():
            self.stream.write(line + "\n")
        self.stream.flush()
        self._log_header_sent = True

    def _header_lines(self) -> list[str]:
        lines: list[str] = []
        if self.scope and self._env.get("CHAOS_ENGINE_HEADER_SHOWN") != "1":
            lines.append(self._aligned_live_row("Scope", _format_scope_label(strip_controls(self.scope)), indent=""))
        if self.project_root and getattr(self, "scope", None) != "user":
            lines.append(self._aligned_live_row("Project", strip_controls(self.project_root), indent=""))
        if self.source_label:
            lines.append(self._aligned_live_row("Source", strip_controls(self.source_label), indent=""))
        if self.commit_label:
            shown = strip_controls(self.commit_label)
            if not self._verbose and len(shown) > 12:
                shown = shown[:12]
            root = (self.project_root or "").rstrip("/\\")
            if root.endswith(("chaos-engine", "chaosengine-harness")):
                shown = f"{shown} (self-host)"
            lines.append(self._aligned_live_row("Commit", shown, indent=""))
        return lines

    def _brand_header(self) -> list[str]:
        repository = ref = ""
        label = self.source_label or ""
        if "@" in label:
            repository, ref = label.rsplit("@", 1)
        elif label:
            repository = label
        wide = self._unicode and self._env.get("TERM") != "dumb" and self._width() >= 32
        header_rows = self._header_lines() if (wide or self._env.get("CHAOS_ENGINE_HEADER_SHOWN") == "1") else None
        return brand_lines(
            width=self._width(),
            color=self._color,
            unicode=self._unicode and self._env.get("TERM") != "dumb",
            lockup=self._tty,
            truecolor=self._caps.color == "truecolor",
            color_level=self._caps.color,
            repository=repository,
            ref=ref,
            sha=self.commit_full or "",
            header=header_rows,
            show_mark=(self._env.get("CHAOS_ENGINE_BRAND_SHOWN") != "1"),
        )

    def _style(self, value: str, role: str) -> str:
        return paint(value, role, color=self._color, intensity=self._intensity)

    def _badge(self, glyph: str) -> str:
        """Three cells: brackets around one status cell, for every spinner frame."""
        cell = glyph[:1] if glyph else " "
        return f"[{cell}]"

    def _checklist_row(self, item: str, *, name_width: int, active: str, check: str, empty: str) -> str:
        sub = self.step_details.get(item)
        sub_suffix = f"  {sub}" if sub else ""
        if item in self.completed_operations:
            mark = self._badge(check)
            duration = self._duration(self._completed_elapsed.get(item, 0.0))
            plain = self._truncate(f"  {mark} {item:<{name_width}}  {duration}{sub_suffix}")
            return plain.replace(mark, self._style(mark, "ok"), 1)
        if item == self.failed_operation:
            mark = self._badge(status_glyph("fail", unicode=self._unicode))
            plain = self._truncate(f"  {mark} {item:<{name_width}}  failed{sub_suffix}")
            painted = plain.replace(mark, self._style(mark, "fail"), 1)
            if not sub and painted.endswith("failed"):
                painted = painted[:-6] + self._style("failed", "fail")
            return painted
        if item == self.current_operation or item in self._in_flight:
            mark = self._badge(active)
            plain = self._truncate(f"  {mark} {item:<{name_width}}  running{sub_suffix}")
            painted = plain.replace(mark, self._style(mark, "accent"), 1)
            if not sub and painted.endswith("running"):
                painted = painted[:-7] + self._style("running", "accent")
            return painted
        return self._style(self._truncate(f"  {self._badge(empty)} {item}"), "dim")

    def _rail_prefix(self) -> str:
        branch = "└─ " if self._unicode else "+- "
        return _RAIL_INDENT + branch

    def _rail_lines(self, now: float, elapsed: float) -> list[str]:
        """At most two detail lines under the running step. No Trace or Status row."""
        prefix = self._rail_prefix()
        operations = [op for op in self._operations() if op != "Roll back"]
        done = sum(1 for item in operations if item in self.completed_operations)
        total = max(self._planned_total, len(operations))
        separator = " · " if self._unicode else " | "
        metrics = [f"{done}/{total}", f"Elapsed {self._duration(elapsed)}"]
        if self._transfer_stalled(now):
            metrics.append("waiting for data")
        else:
            rate = self._download_rate()
            if rate is not None:
                metrics.append(self._size(rate))
        rows: list[str] = []
        if self.detail:
            for line in layout_lines(strip_controls(self.detail), self._width(), hyperlinks=self._hyperlinks):
                shown = prefix + line
                rows.append(shown if line_may_exceed_width(line) else self._truncate(shown))
                if len(rows) >= 2:
                    return rows[:2]
        if len(rows) < 2:
            rows.append(self._truncate(prefix + separator.join(metrics)))
        return rows[:2]

    def _hide_cursor(self) -> None:
        if self._cursor_hidden or not self.cursor:
            return
        self.stream.write("\x1b[?25l")
        self._cursor_hidden = True
        _arm_live_reporter(self)

    def _restore_cursor(self) -> None:
        clear_progress = self._progress_shown
        restore_cursor = self._cursor_hidden
        if not clear_progress and not restore_cursor:
            return
        self._progress_shown = False
        self._cursor_hidden = False
        try:
            if clear_progress:
                self.stream.write("\x1b]9;4;0\x07")
            if restore_cursor:
                self.stream.write("\x1b[?25h")
            self.stream.flush()
        except (OSError, ValueError):
            return

    def _install_stderr_proxy(self) -> None:
        if self._stderr_proxy is not None or sys.stderr is not self.stream:
            return
        proxy = _StderrProxy(self, self.stream)
        self._stderr_proxy = proxy
        sys.stderr = proxy

    def _remove_stderr_proxy(self) -> None:
        proxy = self._stderr_proxy
        if proxy is None:
            return
        if sys.stderr is proxy:
            sys.stderr = proxy._original
        self._stderr_proxy = None

    def note(self, text: str) -> None:
        """One stray stderr line above the live frame. Log mode appends it once."""
        if self.mode in {"quiet", "json"}:
            return
        message = " ".join(str(text).split())
        if not message:
            return
        with self._lock:
            self._last_progress_at = self.clock()
            if not self.cursor or self._lines <= 0:
                self.stream.write(message + "\n")
                self.stream.flush()
                return
            self._in_note = True
            try:
                self.stream.write(f"\x1b[{self._lines}F\x1b[J")
                self._lines = 0
                shown = fit_visible_cells(message, max(1, self._width() - 1), unicode=self._unicode)
                self.stream.write(shown + "\n")
                self._render_locked()
            finally:
                self._in_note = False

    def _render_locked(self) -> None:
        if self._env.get("CHAOS_ENGINE_QUIET") == "1" or self.mode == "quiet":
            return
        operations = self._operations()
        now = self.clock()
        elapsed = max(0.0, now - self.started)
        frames = SPINNER_UNICODE if self._unicode else SPINNER_ASCII
        active = frames[self._frame % len(frames)]
        check = status_glyph("ok", unicode=self._unicode)
        empty = status_glyph("pending", unicode=self._unicode)
        name_width = max((len(item) for item in operations), default=0)
        lines = [""]
        header = self._brand_header()
        if header:
            lines.extend(header)
            lines.append("")
        for item in operations:
            lines.append(
                self._checklist_row(item, name_width=name_width, active=active, check=check, empty=empty)
            )
            if item == self.failed_operation and self.failure_cause:
                cause_line = self._cause_line()
                if cause_line:
                    lines.append(cause_line)
            elif item == self.current_operation:
                lines.extend(self._rail_lines(now, elapsed))
        budget = max(1, self._width() - 1)
        lines = [
            line
            if _commit_row_keeps_full_sha(line)
            else fit_visible_cells(line, budget, unicode=self._unicode)
            for line in lines
        ]
        if self.cursor and self._lines and self._last_rendered_lines == lines:
            return
        self._last_rendered_lines = list(lines)
        self._hide_cursor()
        if self.cursor and self._env.get("TERM") != "dumb":
            self.stream.write("\x1b]9;4;1;50\x07")
            self._progress_shown = True
            self.stream.write("\x1b[?2026h")
        if self.cursor and self._lines:
            self.stream.write(f"\x1b[{self._lines}F")
        suffix = "\x1b[K" if self.cursor else ""
        self.stream.write("\n".join(line + suffix for line in lines) + "\n")
        if self.cursor:
            self.stream.write("\x1b[J")
            self._install_stderr_proxy()
            if self._env.get("TERM") != "dumb":
                self.stream.write("\x1b[?2026l")
        self.stream.flush()
        self._lines = len(lines)

    def success(
        self,
        project: Path,
        doctor: dict[str, object],
        clients: dict[str, object],
        *,
        repository: str,
        include_heal_handoff: bool = False,
        scope: str = "project",
        state_root: Path | None = None,
        coexistence: str = "",
    ) -> None:
        commit = doctor.get("commit") if isinstance(doctor, dict) else None
        if not isinstance(commit, str) or len(commit) != 40:
            commit = None
        doctor_status = doctor.get("status") if isinstance(doctor, dict) else None
        if not isinstance(doctor_status, str) or not doctor_status:
            doctor_status = "unknown"
        if doctor_status == "healthy" and not include_heal_handoff and scope != "user":
            clear_stale_install_failure_artifacts(project, keep_backup=True)
        components = doctor.get("components") if isinstance(doctor, dict) else None
        healthy, _legacy_total, _legacy_att = doctor_component_counts(components)
        total = len([v for v in components.values() if isinstance(v, dict)]) if isinstance(components, dict) else _legacy_total
        attention = _grouped_attention_items(components)
        blockers = doctor_blocker_rows(doctor)
        if doctor_status == "recovery-required" and blockers and total and healthy >= total:
            healthy = max(0, total - len(blockers))
        elapsed = self._duration(max(0.0, self.clock() - self.started))
        extra: list[str] = []
        published_url: str | None = None
        handoff = (
            (Path(state_root) / "merge-handoff.md")
            if state_root is not None
            else (Path(project) / ".chaos-engine-state" / "merge-handoff.md")
        )
        user_heal = (Path(state_root) / "heal-handoff.md") if (scope == "user" and state_root is not None) else None
        if user_heal is not None and user_heal.is_file() and not user_heal.is_symlink():
            u_prompt = _user_heal_prompt_from_doctor(doctor, user_heal)
            if u_prompt:
                extra.extend(
                    [
                        "Heal handoff",
                        f"Details: {user_heal.as_posix()} (or run `chaosengine-harness heal`)",
                        "Launch your agent with this prompt:",
                        f"`{u_prompt}`",
                    ]
                )
        upgrade_report = (
            (Path(state_root) / "upgrade-report.md")
            if state_root is not None
            else (Path(project) / ".chaos-engine-state" / "upgrade-report.md")
        )
        if upgrade_report.is_file() and not upgrade_report.is_symlink():
            extra.extend(["Upgrade report", "Details: " + upgrade_report.as_posix()])
        if scope != "user" and handoff.is_file() and not handoff.is_symlink():
            doctor_cli = "py -3" if os.name == "nt" else "python3"
            doctor_command = f"{doctor_cli} .chaos-engine/install.py doctor --project ."
            prompt = (
                "Merge ChaosEngine host configuration using "
                ".chaos-engine-state/merge-handoff.md. Follow "
                "chaos-engine/references/installer-program.md deterministic merge. "
                "Preserve every foreign handler and MCP server. Apply only the listed "
                f"owned blocks. Then run {doctor_command} and follow each fix-next."
            )
            extra.extend(
                [
                    "Merge handoff",
                    "Core is installed. Some host files were left unchanged. Details: "
                    + handoff.as_posix(),
                    f"`{prompt}`",
                ]
            )
        overlay_handoff = project / ".chaos-engine-state" / "overlay-handoff.md"
        if overlay_handoff.is_file() and not overlay_handoff.is_symlink():
            doctor_cli = "py -3" if os.name == "nt" else "python3"
            doctor_command = f"{doctor_cli} .chaos-engine/install.py doctor --project ."
            prompt = (
                "Heal ChaosEngine overlay using .chaos-engine-state/overlay-handoff.md. "
                "Copy only the listed owned files from chaos-engine/ to .chaos-engine/ "
                "(byte-identical; create parents as needed). Preserve every foreign "
                "overlay bit. Rewrite .chaos-engine/manifest.json files digests to match "
                f"the overlay. Then run {doctor_command} and follow each fix-next."
            )
            extra.extend(
                [
                    "Overlay handoff",
                    "Core is installed. Owned overlay bytes still diverge from local SOURCE. "
                    "Details: .chaos-engine-state/overlay-handoff.md",
                    "Launch your agent with this prompt:",
                    f"`{prompt}`",
                ]
            )
        heal = project / HEAL_HANDOFF_RELATIVE
        if include_heal_handoff and heal.is_file() and not heal.is_symlink():
            issue_url = "the GitHub issue linked in .chaos-engine-state/heal-handoff.md"
            try:
                for line in heal.read_text(encoding="utf-8").splitlines():
                    if line.startswith("Issue: "):
                        issue_url = line.split("Issue: ", 1)[1].strip()
                        break
            except OSError:
                # Keep the fallback issue locator when the handoff file cannot be read.
                pass
            if issue_url.startswith("https://"):
                published_url = issue_url
            doctor_cli = "py -3" if os.name == "nt" else "python3"
            doctor_command = f"{doctor_cli} .chaos-engine/install.py doctor --project ."
            prompt = heal_handoff_prompt(
                doctor_command,
                issue_url,
                artifacts=present_state_artifacts(project),
            )
            extra.extend(
                [
                    "Heal handoff",
                    "Core is installed. Continue with one agent step. Details: "
                    + HEAL_HANDOFF_RELATIVE,
                    "Open issue:" if "issues/new?" in issue_url else "GitHub issue:",
                    issue_url,
                    "Launch your agent with this prompt:",
                    f"`{prompt}`",
                ]
            )
        if commit is not None and not self.commit_label:
            self._remember_commit(commit)
        client_map = clients if isinstance(clients, dict) else {}
        trace_path = (
            (Path(state_root) / "install-trace.json").as_posix()
            if state_root is not None
            else install_trace_path(Path(project)).as_posix()
        )
        version_root = (
            (Path(project) / ".chaos-engine")
            if (Path(project) / ".chaos-engine").is_dir()
            else Path(state_root or project)
        )
        self.install_receipt = install_receipt_document(
            commit=commit,
            doctor_status=doctor_status,
            healthy=healthy,
            total=total,
            clients=client_map,
            trace=trace_path,
            version=product_version(version_root if (version_root / "VERSION").is_file() else None),
        )
        self.close()
        write_install_receipt(Path(project), self.install_receipt, state_root=state_root)
        if doctor_status in UNHEALTHY_DOCTOR_STATUSES:
            # #134/#722: a non-healthy doctor after the steps is the failure panel;
            # never leave Verify marked green above the failure headline.
            for verify_label in ("Verify", "Verify installation"):
                if verify_label in self.completed_operations:
                    self.completed_operations.remove(verify_label)
            if not self.failed_operation:
                self.failed_operation = "Verify" if "Verify" in self._operations() else "Verify installation"
            self.summary_printed = True
            if not self.failure_cause:
                ratio = f" ({healthy}/{total})" if total else ""
                note = ""
                if blockers:
                    note = f" — {len(blockers)} blocking check(s) failed"
                    extra_lines = []
                    for row in blockers:
                        extra_lines.append(f"! {row['name']}: {row['reason']}")
                        if row.get("fixNext"):
                            extra_lines.append(f"Fix: {row['fixNext']}")
                    note = note + "\n" + "\n".join(extra_lines)
                self.failure_cause = f"Doctor {doctor_status}{ratio}{note}"
            emit_install_failure(
                "CE-INSTALL-FAILED",
                InstallHealthError(
                    self.failed_operation or "Verify installation",
                    doctor if isinstance(doctor, dict) else {},
                ),
                repository,
                reporter=self,
                project=Path(project),
                published_url=published_url,
            )
            return
        if (
            self._env.get("CHAOS_ENGINE_QUIET") == "1"
            or self._env.get("CHAOS_ENGINE_JSON") == "1"
            or self.mode in {"quiet", "json"}
        ):
            return
        report = format_install_report(
            project=project,
            doctor_status=doctor_status,
            healthy=healthy,
            total=total,
            attention=attention,
            commit=commit,
            clients=client_map,
            repository=repository,
            source_label=self.source_label,
            elapsed=elapsed,
            extra_blocks=extra,
            color=self._color,
            intensity=self._intensity,
            unicode=self._unicode,
            width=self._width(),
            probes={} if scope == "user" else installed_host_probes(project),
            hyperlinks=self._hyperlinks,
            verbose=self._verbose,
            show_receipt_lines=self.mode != "tty",
            blockers=blockers if doctor_status == "recovery-required" else None,
            scope=scope,
            state_root=state_root,
            coexistence=coexistence,
        )
        self.summary_printed = True
        if self.cursor:
            block = self._brand_header()
            if block:
                block.append("")
            frames = SPINNER_UNICODE if self._unicode else SPINNER_ASCII
            active = frames[self._frame % len(frames)]
            check = status_glyph("ok", unicode=self._unicode)
            empty = status_glyph("pending", unicode=self._unicode)
            operations = self._operations()
            name_width = max((len(item) for item in operations), default=0)
            block.extend(
                self._checklist_row(item, name_width=name_width, active=active, check=check, empty=empty)
                for item in operations
            )
            budget = max(1, self._width() - 1)
            block = [
                line
                if _commit_row_keeps_full_sha(line)
                else fit_visible_cells(line, budget, unicode=self._unicode)
                for line in block
            ]
            if block:
                self.stream.write("\n".join(block) + "\n")
        elif self.commit_label and not self._commit_logged:
            self.stream.write(self._aligned_live_row("Commit", self.commit_label) + "\n")
            self._commit_logged = True
        self.stream.write(report)
        self.stream.flush()

    def _cause_line(self) -> str | None:
        if not self.failure_cause:
            return None
        prefix = self._rail_prefix()
        cause = strip_controls(self.failure_cause)
        shown = prefix + cause
        return shown if line_may_exceed_width(cause) else self._truncate(shown)

    def show_failure_panel(self, panel: str) -> None:
        """Reprint the checklist on a TTY, then the failure panel. Log mode appends."""
        self.summary_printed = True
        if self.cursor and self.mode not in {"quiet", "json"}:
            block = self._brand_header()
            if block:
                block.append("")
            frames = SPINNER_UNICODE if self._unicode else SPINNER_ASCII
            active = frames[self._frame % len(frames)]
            check = status_glyph("ok", unicode=self._unicode)
            empty = status_glyph("pending", unicode=self._unicode)
            operations = self._operations()
            name_width = max((len(item) for item in operations), default=0)
            for item in operations:
                block.append(
                    self._checklist_row(
                        item, name_width=name_width, active=active, check=check, empty=empty
                    )
                )
                if item == self.failed_operation:
                    cause_line = self._cause_line()
                    if cause_line:
                        block.append(cause_line)
            budget = max(1, self._width() - 1)
            block = [
                line
                if _commit_row_keeps_full_sha(line)
                else fit_visible_cells(line, budget, unicode=self._unicode)
                for line in block
            ]
            if block:
                self.stream.write("\n".join(block) + "\n")
        self.stream.write(panel)
        self.stream.flush()

    def close(self) -> None:
        self._stop.set()
        thread = self._thread
        if (
            thread is not None
            and thread is not threading.current_thread()
            and thread.ident is not None
        ):
            thread.join(timeout=1.5)
        self._thread = None
        with self._lock:
            if self._progress_shown:
                self._progress_shown = False
                try:
                    self.stream.write("\x1b]9;4;0\x07")
                except (OSError, ValueError):
                    pass
            if self.cursor and self._lines:
                self.stream.write(f"\x1b[{self._lines}F\x1b[J")
                self.stream.flush()
            self._lines = 0
            self._restore_cursor()
            self._remove_stderr_proxy()
            _release_live_reporter(self)



def _report_style(value: str, role: str, *, enabled: bool, intensity: bool = False) -> str:
    mapped = {"2": "dim", "32": "ok", "31": "fail", "1;91": "fail-bright", "33": "warn", "36": "accent"}.get(role, role)
    return paint(value, mapped, color=enabled, intensity=intensity)


def _align_report(
    label: str,
    value: str,
    *,
    color: bool = False,
    intensity: bool = False,
    indent: str = "  ",
) -> str:
    painted = _report_style(f"{label:<10}", "dim", enabled=color, intensity=intensity)
    return f"{indent}{painted} {value}"


def format_first_session_brief(*, clients: dict[str, object] | None = None) -> str:
    """Return the First-session brief heading followed by three numbered next steps."""
    client_names = sorted(clients) if isinstance(clients, dict) else []
    if client_names:
        open_host = (
            "Open one activated host ("
            + ", ".join(client_names)
            + ") in this project."
        )
    else:
        open_host = (
            "Open any supported host in this project "
            "(Codex, Claude Code, Grok, Gemini, or GitHub Copilot)."
        )
    lines = [
        "First-session brief:",
        "  To get started:",
        f"    1. {open_host}",
        "    2. Ask the agent to load / use the `chaos-engine` skill.",
        "    3. Run a small sample task (for example: ask doctor status, or a one-file reversible edit).",
    ]
    return "\n".join(lines) + "\n"


def format_landed_untracked_lines() -> list[str]:
    """Return Landed/Untracked receipt lines (folded under Guide/Trace)."""
    return [
        "  Landed: portable core (`.chaos-engine/`), lifecycle hooks, five host adapters,",
        "    Caveman + Ponytail companions, self-improve skill, Memory / MemPalace / Graphify store tooling.",
        "  Untracked: generated indexes, caches, receipts, and runtimes",
        "    (`.chaos-engine-runtime*`, dependency/host receipts, `graphify-out`, local tool caches).",
        "    Canonical adapters and config stay trackable.",
    ]


def doctor_blocker_rows(doctor: object) -> list[dict[str, str]]:
    """Escalating checks, else unhealthy components. Empty when doctor is not a dict."""
    if not isinstance(doctor, dict):
        return []
    rows: list[dict[str, str]] = []
    raw = doctor.get("escalatingChecks")
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            rows.append({
                "name": str(item.get("name")),
                "reason": str(item.get("reason") or item.get("detail") or item.get("status") or ""),
                "fixNext": str(item.get("fixNext") or ""),
            })
    if rows:
        return rows
    components = doctor.get("components")
    if isinstance(components, dict):
        for name, item in components.items():
            if not isinstance(item, dict):
                continue
            status = str(item.get("status") or "")
            if status not in {"recovery-required", "broken", "failed", "invalid"}:
                continue
            rows.append({
                "name": str(name),
                "reason": str(item.get("detail") or item.get("reason") or status),
                "fixNext": str(item.get("fixNext") or ""),
            })
    return rows


def is_non_actionable_doctor_component(name: str, row: Mapping[str, object]) -> bool:
    """Return True when a doctor component row requires no attention (#943)."""
    status = str(row.get("status") or "").strip().lower()
    impact = str(row.get("taskImpact") or "").strip().lower()
    detail = str(row.get("detail") or "").strip().lower()
    fix_next = str(row.get("fixNext") or "").strip().lower()
    return (
        status in {"healthy", "compatible-legacy"}
        or (status == "absent" and impact == "optional")
        or (
            status == "sync-advisory"
            and (
                "not current for this worktree" in detail
                or "not current for this worktree" in fix_next
            )
        )
        or (status == "warn" and impact == "advisory" and str(name) != "dual-layer")
    )


def doctor_component_counts(components: object) -> tuple[int, int, tuple[str, ...]]:
    """Count components the way `install.py doctor` does (#6493, #943).

    A component is healthy when ``is_non_actionable_doctor_component`` holds.
    Remaining actionable rows are named in ``attention``.
    """
    healthy = 0
    total = 0
    attention: list[str] = []
    if isinstance(components, dict):
        for name in sorted(str(item) for item in components):
            item = components[name]
            if not isinstance(item, dict):
                continue
            total += 1
            status = str(item.get("status") or "unknown")
            if is_non_actionable_doctor_component(name, item):
                healthy += 1
            else:
                attention.append(f"{name} {status}")
    return healthy, total, tuple(attention)


def _grouped_attention_items(components: object) -> tuple[object, ...]:
    """Return grouped 4-tuples `(label, status, detail, fix_next)` for actionable issues (#940, #943)."""
    if not isinstance(components, dict):
        return ()
    grouped: dict[tuple[str, str, str], list[str]] = {}
    passthrough: list[object] = []
    for name in sorted(str(item) for item in components):
        item = components[name]
        if not isinstance(item, dict):
            continue
        if is_non_actionable_doctor_component(name, item):
            continue
        status = str(item.get("status") or "unknown")
        detail = str(item.get("detail") or "")
        fix_next = str(item.get("fixNext") or "")
        if name.startswith("identity:") and detail:
            grouped.setdefault((status, detail, fix_next), []).append(name.split(":", 1)[1])
        else:
            passthrough.append(
                (
                    name,
                    status,
                    detail or f"{name} reported status={status}",
                    fix_next or "Run `chaosengine-harness heal`.",
                )
            )
    items: list[object] = []
    for (status, detail, fix_next), hosts in grouped.items():
        label = f"identity:{','.join(hosts)}"
        items.append((label, status, detail, fix_next or "Run `chaosengine-harness heal`."))
    items.extend(passthrough)
    return tuple(items)


def _user_heal_prompt_from_doctor(doctor: object, handoff_path: Path) -> str:
    components = doctor.get("components") if isinstance(doctor, dict) else None
    grouped = _grouped_attention_items(components)
    if not grouped:
        return ""
    summary_parts = []
    for entry in grouped:
        if isinstance(entry, tuple) and len(entry) >= 3:
            summary_parts.append(f"{entry[0]} ({entry[1]}): {entry[2]}")
        else:
            summary_parts.append(str(entry))
    return (
        "Heal ChaosEngine user install issues ("
        + "; ".join(summary_parts)
        + f"). Details: `{handoff_path.as_posix()}`. Then verify with `chaosengine-harness doctor --scope user --json`."
    )


def final_install_doctor(target: Path, project: Path, fallback: dict[str, object]) -> dict[str, object]:
    """Run `install.py doctor`'s exact checks from the installed core (#6493).

    The downloaded installer's folder is already deleted at this point, so its
    sibling probes (companions, identity, overlay, shared-store freshness) would
    be skipped silently and the summary would count fewer, healthier components.
    """
    run = installed_core_doctor(target)
    if run is None:
        return fallback
    try:
        document = run(project, probe_retrieve=True)
    except (OSError, RuntimeError, ValueError, TypeError, ImportError, subprocess.SubprocessError):
        return fallback
    return document if isinstance(document, dict) else fallback


def installed_core_doctor(target: Path):
    """Return the installed core's ``doctor_with_dependencies``, or None (#6499).

    The downloaded installer's folder is gone after install, so only the installed
    core still sees every sibling probe that ``install.py doctor`` runs.
    """
    core = Path(target) / "install.py"
    if not core.is_file():
        return None
    try:
        run = runpy.run_path(str(core)).get("doctor_with_dependencies")
    except (OSError, RuntimeError, ValueError, TypeError, ImportError, SyntaxError):
        return None
    return run if callable(run) else None


def verify_gate_doctor(installer, target: Path, project: Path) -> dict[str, object]:
    """Verify gate from the installed core so it checks what ``install.py doctor`` does (#6499)."""
    run = installed_core_doctor(target) or installer.doctor_with_dependencies
    return run(project, verify_clients=False)


def install_receipt_document(
    *,
    commit: str | None,
    doctor_status: str,
    healthy: int,
    total: int,
    clients: dict[str, object],
    trace: str,
    version: str | None = None,
) -> dict[str, object]:
    """Machine receipt. The same object is written to disk and added to ``--json``."""
    document: dict[str, object] = {
        "commit": commit,
        "doctorStatus": doctor_status,
        "doctorHealthy": int(healthy),
        "doctorTotal": int(total),
        "clients": dict(clients) if isinstance(clients, dict) else {},
        "trace": trace,
    }
    if valid_commit_version(version) or (isinstance(version, str) and version.strip() == _LAUNCH_VERSION):
        document["version"] = str(version).strip()
    return document


def attach_install_receipt(result: dict[str, object], reporter: object) -> dict[str, object]:
    """Add the receipt object to an install result. Existing keys stay put."""
    receipt = getattr(reporter, "install_receipt", None)
    if not isinstance(receipt, dict):
        return result
    merged = dict(result)
    merged["installReceipt"] = receipt
    return merged


def write_install_receipt(
    project: Path, document: dict[str, object], *, state_root: Path | None = None
) -> Path | None:
    """Write ``install-receipt.json`` under *state_root* or ``.chaos-engine-state``."""
    if state_root is not None:
        path = Path(state_root) / "install-receipt.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return path
    root = Path(project)
    try:
        if not root.is_dir():
            return None
    except OSError:
        return None
    path = root / ".chaos-engine-state" / "install-receipt.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


_CODEX_TRUST_STATUSES = frozenset({"configured", "disabled", "unsupported"})


def summarize_install_hosts(
    *,
    detected: list[tuple[str, str, bool]],
    activated: dict[str, object],
    probes: dict[str, dict] | None,
    verbose: bool,
) -> tuple[list[str], list[str]]:
    """Active host phrases, plus action lines. Inactive hosts stay hidden unless verbose."""
    detected_map = {host_id: found for host_id, _label, found in detected}
    activated_names = {str(name).casefold() for name in activated}
    probe_map = probes or {}
    phrases: list[str] = []
    actions: list[str] = []
    for host_id, _command, label in HOST_DETECT_COMMANDS:
        found = bool(detected_map.get(host_id))
        turned_on = host_id in activated_names or any(
            name == host_id or name.startswith(f"{host_id}-") for name in activated_names
        )
        probe = probe_map.get(host_id)
        probe = probe if isinstance(probe, dict) else None
        needs_trust = (
            host_id == "codex"
            and probe is not None
            and probe.get("status") in _CODEX_TRUST_STATUSES
        )
        grok_action = (
            host_id == "grok"
            and probe is not None
            and probe.get("status") not in {None, "healthy", "absent"}
            and (found or turned_on)
        )
        if not (found or turned_on or needs_trust) and not verbose:
            continue
        if needs_trust:
            state = "needs /hooks trust"
        elif host_id == "copilot" and found and not turned_on:
            state = "IDE"
        elif turned_on or (
            host_id == "grok" and probe is not None and probe.get("status") == "healthy"
        ):
            state = "active"
        elif found:
            state = "on PATH"
        else:
            state = "not on PATH"
        phrases.append(f"{host_id} ({state})")
        if needs_trust:
            actions.append(f"{label}: run /hooks once to trust .codex/hooks.json")
        elif grok_action:
            actions.append(f"{label}: run /hooks-trust, then reload hooks")
    known_ids = {host_id for host_id, _command, _label in HOST_DETECT_COMMANDS}
    for extra in sorted(activated_names):
        if extra in known_ids or any(extra.startswith(f"{hid}-") for hid in known_ids):
            continue
        phrases.append(f"{extra} (active)")
    return phrases, actions


def _summary_readiness(
    *,
    unhealthy: bool,
    doctor_status: str,
    healthy: int,
    total: int,
    elapsed: str,
    unicode: bool,
    color: bool,
    intensity: bool,
    has_attention: bool = False,
    blocking: int = 0,
) -> str:
    """One readiness line. An unhealthy doctor is not a success headline."""
    attention_count = 0
    if has_attention and total:
        attention_count = max(total - healthy, 1)
    if unhealthy:
        glyph = status_glyph("fail" if doctor_status == "recovery-required" else "warn", unicode=unicode)
        text = f"Doctor {doctor_status}"
        if total:
            text += f" ({healthy}/{total})"
        if doctor_status == "recovery-required" and blocking:
            text += f" — {blocking} blocking check(s) failed"
        role = "31" if doctor_status == "recovery-required" else "33"
    elif has_attention or (total and healthy < total):
        glyph = status_glyph("warn", unicode=unicode)
        sep = " · " if unicode else " - "
        ratio = f"{healthy}/{total}" if total else doctor_status
        note = f" ({attention_count} needs attention)" if attention_count else ""
        text = f"Installed in {elapsed}{sep}Doctor {ratio}{note}"
        role = "33"
    else:
        glyph = status_glyph("ok", unicode=unicode)
        sep = " · " if unicode else " - "
        ratio = f" ({healthy}/{total})" if total else ""
        text = f"Installed in {elapsed}{sep}Doctor {doctor_status}{ratio}"
        role = "32"
    return (
        "  "
        + _report_style(glyph, role, enabled=color, intensity=intensity)
        + " "
        + _report_style(text, role, enabled=color, intensity=intensity)
    )


def _active_next_hosts(
    clients: dict[str, object],
    probes: dict[str, dict] | None,
) -> list[str]:
    """Active host ids from activated clients and healthy probes."""
    names: set[str] = set()
    if isinstance(clients, dict):
        names.update(str(name) for name in clients)
    if isinstance(probes, dict):
        for host, probe in probes.items():
            if isinstance(probe, dict) and probe.get("status") == "healthy":
                names.add(str(host))
    return sorted(names)


PLAIN_NEXT_HOST_LINE = (
    "Open your AI coding host in this folder "
    "(Claude Code, Codex, GitHub Copilot, Grok, Gemini CLI, Cursor, OpenCode, or Antigravity) "
    "and invoke `/chaos-engine`."
)


def _summary_next_lines(
    project: Path,
    clients: dict[str, object],
    *,
    color: bool,
    intensity: bool,
    detected: list[tuple[str, str, bool]] | None = None,
    probes: dict[str, dict] | None = None,
    scope: str = "project",
    coexistence: str = "",
) -> list[str]:
    heading = "  " + _report_style("Next", "dim", enabled=color, intensity=intensity)
    if scope == "user":
        out = [heading, f"    1. {PLAIN_NEXT_HOST_LINE}"]
        if coexistence == "project-wins":
            out.append("    2. This folder has .chaos-engine/. The project install wins over the user layer.")
        return out
    names = _active_next_hosts(clients, probes)
    detected_list = detect_install_hosts() if detected is None else detected
    any_detected = any(found for _host, _label, found in detected_list)
    doctor = installer_cli_prefix(project)
    if doctor is None:
        doctor = "py -3 .chaos-engine/install.py" if os.name == "nt" else "python3 .chaos-engine/install.py"
    if names:
        opened = "Open " + ", ".join(names) + " in this project and invoke /chaos-engine"
        second = f"Run {doctor} doctor --project . anytime"
    elif any_detected:
        opened = "Open a host in this project and invoke /chaos-engine"
        second = f"Run {doctor} doctor --project . anytime"
    else:
        opened = (
            "No supported AI agent was detected. Install or open a supported host "
            "(Claude Code, Codex, Cursor, Grok, Gemini CLI, OpenCode, or Antigravity) in this project"
        )
        second = f"Run {doctor} doctor --project . to verify and register hosts once installed"
    return [heading, f"    1. {opened}", f"    2. {second}"]


def _linked_or_plain(path: Path, label: str, *, hyperlinks: bool) -> str:
    if not hyperlinks:
        return label
    try:
        target = path.resolve().as_uri()
    except (OSError, ValueError):
        return label
    return osc8(target, label)


def format_install_report(
    *,
    project: Path,
    doctor_status: str,
    healthy: int,
    total: int,
    commit: str | None,
    clients: dict[str, object],
    attention: tuple[str, ...] = (),
    repository: str,
    source_label: str | None,
    elapsed: str,
    extra_blocks: list[str] | None = None,
    color: bool = False,
    intensity: bool = False,
    unicode: bool = False,
    width: int = 80,
    probes: dict[str, dict] | None = None,
    hyperlinks: bool = False,
    verbose: bool = False,
    show_receipt_lines: bool = True,
    blockers: list | None = None,
    scope: str = "project",
    state_root: Path | None = None,
    coexistence: str = "",
) -> str:
    """Render the finish summary. Project, Source, and Commit stay in the header.

    ``show_receipt_lines`` keeps the four receipt text lines (log mode). A TTY
    shows a receipt link instead. The long brief and host cards are verbose-only.
    """
    unhealthy = doctor_status in UNHEALTHY_DOCTOR_STATUSES
    blocker_rows = [row for row in (blockers or []) if isinstance(row, dict)]
    if doctor_status == "recovery-required" and blocker_rows and total and healthy >= total:
        healthy = max(0, total - len(blocker_rows))
    client_names = sorted(clients) if isinstance(clients, dict) else []
    detected = detect_install_hosts()
    phrases, actions = summarize_install_hosts(
        detected=detected,
        activated=clients if isinstance(clients, dict) else {},
        probes=probes,
        verbose=verbose,
    )
    separator = " · " if unicode else " | "
    lines = [
        "",
        _summary_readiness(
            unhealthy=unhealthy,
            doctor_status=doctor_status,
            healthy=healthy,
            total=total,
            elapsed=elapsed,
            unicode=unicode,
            color=color,
            intensity=intensity,
            has_attention=bool(attention) or bool(total and healthy < total),
            blocking=len(blocker_rows) if doctor_status == "recovery-required" else 0,
        ),
    ]
    for row in blocker_rows:
        lines.append(f"  ! {row.get('name')}: {row.get('reason')}")
        if row.get("fixNext"):
            lines.append(f"    Fix: {row.get('fixNext')}")
    plain_notes: list[str] = []
    for item in attention:
        if isinstance(item, tuple) and len(item) >= 4:
            component, status, reason, fix_next = item[:4]
            lines.append(f"  {component} {status}: {reason}")
            lines.append(f"    Fix: {fix_next}")
        else:
            plain_notes.append(str(item))
    if plain_notes:
        lines.append("  Needs attention: " + ", ".join(plain_notes))
    host_fallback = (
        "none detected (no supported AI agent on PATH; harness files installed)"
        if not any(found for _h, _l, found in detected)
        else "none active"
    )
    joined = separator.join(phrases) if phrases else host_fallback
    stack_hosts = bool(phrases) and (
        width < 75 or len(phrases) >= 3 or len(joined) + 13 > width
    )
    if not stack_hosts:
        lines.append(_align_report("Hosts", joined, color=color, intensity=intensity))
    else:
        mark_active = "●" if unicode else "*"
        mark_trust = "◐" if unicode else "~"
        mark_path = "○" if unicode else "-"
        first = True
        for phrase in phrases:
            if "needs" in phrase:
                mark = mark_trust
            elif "active" in phrase:
                mark = mark_active
            else:
                mark = mark_path
            label = "Hosts" if first else ""
            lines.append(
                _align_report(label, f"{mark} {phrase}", color=color, intensity=intensity)
            )
            first = False
    if scope == "user":
        lines.append(
            _align_report(
                "Scope",
                "Global (user — active in every folder)"
                if unicode
                else "Global (user - active in every folder)",
                color=color,
                intensity=intensity,
            )
        )
    elif scope == "both":
        lines.append(
            _align_report(
                "Scope",
                "Project + user-scoped (overlay + global)",
                color=color,
                intensity=intensity,
            )
        )
    else:
        lines.append(
            _align_report(
                "Scope",
                "Project-scoped (.chaos-engine in this workspace)",
                color=color,
                intensity=intensity,
            )
        )
    guide = installer_user_guide_url(repository)
    for action in actions:
        lines.append(_align_report("Action", action, color=color, intensity=intensity))
        # The doc link stays on the action, not only on the Guide row.
        # One line keeps the URL whole when the action sentence already fills width 80.
        shown = osc8(guide, guide) if hyperlinks else guide
        lines.append("             " + shown)
    if extra_blocks:
        lines.append("")
        handoff_roles = {
            "Merge handoff": "accent",
            "Heal handoff": "fail",
            "Overlay handoff": "warn",
        }
        in_handoff = False
        for block in extra_blocks:
            if block in handoff_roles:
                in_handoff = True
                lines.append("  " + _report_style(block, handoff_roles[block], enabled=color, intensity=intensity))
            elif in_handoff and block and not block.startswith("  "):
                lines.append("  " + block)
            else:
                lines.append(block)
    trace_path = (
        (Path(state_root) / "install-trace.json")
        if state_root is not None
        else install_trace_path(Path(project))
    )
    trace = trace_path.as_posix()
    trace_shown = trace if state_root is not None else ".chaos-engine-state/install-trace.json"
    if not show_receipt_lines:
        plain_trace = _align_report("Trace", trace_shown, color=False)
        if len(plain_trace) <= width:
            shown = _linked_or_plain(trace_path, trace_shown, hyperlinks=hyperlinks)
            lines.append(_align_report("Trace", shown, color=color, intensity=intensity))
        else:
            label = _align_report("Trace", "", color=color, intensity=intensity).rstrip()
            label = re.sub(r" +(\x1b\[0m)?$", r"\1", label)
            lines.append(label)
            # A path stays whole. Wrapping it splits install-trace.json.
            lines.append("  " + _linked_or_plain(trace_path, trace_shown, hyperlinks=hyperlinks))
    if hyperlinks:
        lines.append(
            _align_report("Guide", osc8(guide, link_label(guide)), color=color, intensity=intensity)
        )
    else:
        plain = _align_report("Guide", guide, color=False)
        if len(plain) <= width:
            lines.append(_align_report("Guide", guide, color=color, intensity=intensity))
        else:
            label = _align_report("Guide", "", color=color, intensity=intensity).rstrip()
            label = re.sub(r" +(\x1b\[0m)?$", r"\1", label)
            lines.append(label)
            lines.extend("  " + item for item in layout_lines(guide, max(10, width - 2), hyperlinks=False))
    if show_receipt_lines:
        # Stable machine-readable receipt lines (agents and tests parse these).
        receipt = []
        if commit is not None:
            receipt.append(f"Resolved commit: {commit}")
        if total:
            receipt.append(f"Doctor: {doctor_status} ({healthy}/{total} components healthy)")
        else:
            receipt.append(f"Doctor: {doctor_status}")
        if client_names:
            receipt.append(f"Clients: {', '.join(client_names)}")
        receipt.append(f"Full install trace: {trace}")
        lines.append(
            _align_report(
                "Receipt",
                _report_style(receipt[0], "dim", enabled=color, intensity=intensity),
                color=color,
                intensity=intensity,
            )
        )
        lines.extend(
            "             " + _report_style(item, "dim", enabled=color, intensity=intensity)
            for item in receipt[1:]
        )
    else:
        receipt_path = (
            (Path(state_root) / "install-receipt.json")
            if state_root is not None
            else (Path(project) / ".chaos-engine-state" / "install-receipt.json")
        )
        receipt_label = receipt_path.as_posix() if state_root is not None else ".chaos-engine-state/install-receipt.json"
        plain_receipt = _align_report("Receipt", receipt_label, color=False)
        if len(plain_receipt) <= width:
            lines.append(
                _align_report(
                    "Receipt",
                    _linked_or_plain(
                        receipt_path,
                        receipt_label,
                        hyperlinks=hyperlinks,
                    ),
                    color=color,
                    intensity=intensity,
                )
            )
        else:
            label = _align_report("Receipt", "", color=color, intensity=intensity).rstrip()
            label = re.sub(r" +(\x1b\[0m)?$", r"\1", label)
            lines.append(label)
            lines.append("  " + _linked_or_plain(receipt_path, receipt_label, hyperlinks=hyperlinks))
    if verbose:
        lines.append("")
        started = format_first_session_brief(clients=clients).rstrip("\n")
        if color or intensity:
            started = started.replace(
                "To get started:",
                _report_style("To get started:", "dim", enabled=color, intensity=True),
                1,
            )
        lines.append(started)
        lines.append("")
        lines.append(
            format_host_onboarding_cards(
                detected=detected,
                activated=clients,
                color=color,
                intensity=intensity,
                probes=probes,
            ).rstrip("\n")
        )
        lines.extend(format_landed_untracked_lines())
    lines.append("")
    lines.extend(
        _summary_next_lines(
            Path(project),
            clients if isinstance(clients, dict) else {},
            color=color,
            intensity=intensity,
            detected=detected,
            probes=probes,
            scope=scope,
            coexistence=coexistence,
        )
    )
    if width < 75:
        folded: list[str] = []
        for line in lines:
            folded.extend(_wrap_report_line(line, width, unicode=unicode, hyperlinks=hyperlinks))
        lines = folded
    return "\n".join(lines) + "\n"


def _wrap_report_line(
    line: str, width: int, *, unicode: bool, hyperlinks: bool
) -> list[str]:
    """Wrap narrow report lines while keeping ANSI SGR prefixes and OSC 8 URLs intact."""
    visible = strip_ansi_and_controls(line)
    if len(visible) <= width or line_may_exceed_width(line):
        return [line]
    if "\x1b" not in line:
        return layout_lines(line, width, hyperlinks=hyperlinks) or [line[:width]]
    wrapped_plain = layout_lines(visible, width, hyperlinks=hyperlinks)
    if not wrapped_plain:
        return [fit_visible_cells(line, width, unicode=unicode)]
    prefix_match = re.match(r"^(\s*(?:\x1b\[[0-9;]*m)+[^\x1b\n]+\x1b\[0m)\s+", line)
    if prefix_match:
        styled_prefix = prefix_match.group(1)
        plain_prefix = strip_ansi_and_controls(styled_prefix)
        if wrapped_plain[0].startswith(plain_prefix):
            wrapped_plain[0] = styled_prefix + wrapped_plain[0][len(plain_prefix) :]
        return wrapped_plain
    full_sgr = re.match(r"^(\s*)((?:\x1b\[[0-9;]*m)+)([^\x1b]+)(\x1b\[0m)$", line)
    if full_sgr:
        indent, lead, _body, reset = full_sgr.groups()
        out_lines: list[str] = []
        for idx, part in enumerate(wrapped_plain):
            if idx == 0 and indent and part.startswith(indent):
                out_lines.append(f"{indent}{lead}{part[len(indent):]}{reset}")
            else:
                out_lines.append(f"{lead}{part}{reset}")
        return out_lines
    return [fit_visible_cells(line, width, unicode=unicode)]


def confirm_operation(operation: str, *, input_stream, output) -> None:
    """Confirm one step. ``CI=1`` or ``--yes`` answers without reading stdin."""
    if os.environ.get("CI") == "1" or os.environ.get("CHAOS_ENGINE_NO_INPUT") == "1":
        return
    output.write(f"Confirm {operation}? [y/N] ")
    output.flush()
    if input_stream.readline().strip().casefold() not in {"y", "yes"}:
        raise InstallCancelled(f"ChaosEngine installation cancelled before {operation}")


HOST_DETECT_COMMANDS = (
    ("claude", "claude", "Claude Code"),
    ("codex", "codex", "Codex"),
    ("grok", "grok", "Grok"),
    ("gemini", "gemini", "Gemini"),
    ("copilot", "gh", "GitHub Copilot"),
    ("antigravity", "agy", "Antigravity"),
)

HOST_NEXT_ACTIONS = {
    "claude": "Open Claude Code in this project and ask it to use the chaos-engine skill.",
    "codex": "Start a Codex session in this project and ask it to use chaos-engine.",
    "grok": "Open Grok in this project and ask it to follow AGENTS.md / chaos-engine.",
    "gemini": "Open Gemini CLI in this project and ask it to use the chaos-engine skill.",
    "copilot": "Open this repo in an IDE with GitHub Copilot and ask Copilot to use chaos-engine.",
    "antigravity": "Open Antigravity (agy) in this project and ask it to use the chaos-engine skill.",
}


HOST_ONBOARDING_CARDS = {
    "claude": {
        "label": "Claude Code",
        "path": "marketplace/plugin",
        "how": (
            "Install registers a path-unique local marketplace and installs the "
            "`chaos-engine` (+ companions) plugins at project scope. Restart Claude "
            "Code, then ask it to use the chaos-engine skill."
        ),
        "gap": "Requires the `claude` CLI on PATH for automatic marketplace activation.",
    },
    "codex": {
        "label": "Codex",
        "path": "marketplace/plugin",
        "how": (
            "Install registers a path-unique local marketplace and installs the "
            "`chaos-engine` (+ companions) plugins. Restart Codex so it reloads the "
            "plugin cache, then ask it to use chaos-engine."
        ),
        "gap": "Requires the `codex` CLI on PATH for automatic marketplace activation.",
    },
    "grok": {
        "label": "Grok",
        "path": "file/hook injection",
        "how": (
            "Install writes AGENTS.md guidance and project hooks under `.grok/`. "
            "Open Grok in this project, run `grok inspect --json`, and if "
            "`projectTrusted` is false run `/hooks-trust`, then reload hooks."
        ),
        "gap": (
            "Hook trust is host-gated; doctor stays healthy and reports sync-advisory "
            "until the operator runs `/hooks-trust` when using Grok."
        ),
    },
    "gemini": {
        "label": "Gemini",
        "path": "file/hook injection",
        "how": (
            "Install writes GEMINI.md / `.gemini/settings.json` and the Node "
            "`hooks/launch.js` launcher. Open Gemini CLI in this project and ask it "
            "to use the chaos-engine skill."
        ),
        "gap": (
            "Needs Node.js for the Gemini hook launcher; unsupported native events "
            "stay explicit capability gaps."
        ),
    },
    "copilot": {
        "label": "GitHub Copilot",
        "path": "file/hook injection",
        "how": (
            "Install writes `.github/copilot-instructions.md` and "
            "`.github/hooks/chaos-engine.json`. Open this repo in an IDE with "
            "GitHub Copilot (or Copilot cloud agent) and ask Copilot to use chaos-engine."
        ),
        "gap": (
            "Copilot is IDE/cloud hosted; CLI detection is soft (`gh` / `code` / `cursor`)."
        ),
    },
    "antigravity": {
        "label": "Antigravity",
        "path": "file/hook injection",
        "how": (
            "Install writes AGENTS.md / GEMINI.md, `.agents/skills/chaos-engine/SKILL.md`, "
            "and named lifecycle hooks in `.agents/hooks.json`. Start a new `agy` session "
            "in this project to load the hooks."
        ),
        "gap": (
            "Antigravity treats non-zero hook exits as fail-open; ChaosEngine denies via "
            "exit-0 JSON decisions."
        ),
    },
}


