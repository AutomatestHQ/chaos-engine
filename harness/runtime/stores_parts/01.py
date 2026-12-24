from __future__ import annotations
def merge_documentation_graph(graph_json: Path, indexed: dict) -> dict:
    """Replace generated documentation pages, sections and edges in a Graphify graph.json.
    A section node's label is its heading trail under the page title and its body
    text rides in ``rationale``, which Graphify's query scorer reads.
    """
    try:
        graph = json.loads(graph_json.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        graph = {}
    if not isinstance(graph, dict):
        graph = {}
    nodes = graph.get("nodes")
    edge_key = "links" if "edges" not in graph and "links" in graph else "edges"
    edges = graph.get(edge_key)
    if not isinstance(nodes, list):
        nodes = []
    if not isinstance(edges, list):
        edges = []
    if edge_key == "edges" and isinstance(graph.get("links"), list):
        edges = edges + graph.pop("links")
    nodes = [node for node in nodes if not isinstance(node, dict) or not _is_documentation_id(node.get("id"))]
    doc_targets: dict[tuple[str, str], str] = {}
    doc_edges: list[dict] = []
    pending_links: list[tuple[str, tuple[str, str]]] = []
    for page in indexed.get("pages") or []:
        if not isinstance(page, dict):
            continue
        page_path = str(page.get("path") or "")
        if not page_path:
            continue
        node_id = "docs:" + page_path
        doc_targets[page_path, ""] = node_id
        label, page_text, sections = _documentation_labels(page)
        first_section = next(
            (section for section in page.get("sections") or [] if isinstance(section, dict)), {}
        )
        if first_section.get("level") == 1 and first_section.get("anchor"):
            doc_targets[page_path, str(first_section["anchor"])] = node_id
        node = {
            "id": node_id,
            "label": label,
            "kind": "document",
            "path": page_path,
            "source_file": page_path,
            "file_type": "document",
            "headings": list(page.get("headings") or []),
        }
        if page_text:
            node["rationale"] = page_text[:_SECTION_TEXT_LIMIT]
        nodes.append(node)
        for anchor, section_label, text in sections:
            section_id = f"{node_id}#{anchor}"
            section_node = {
                "id": section_id,
                "label": section_label,
                "kind": "section",
                "path": page_path,
                "source_file": page_path,
                "file_type": "document",
            }
            if text:
                section_node["rationale"] = text
            nodes.append(section_node)
            doc_targets[page_path, anchor] = section_id
            doc_edges.append(_documentation_edge(node_id, section_id, "contains"))
        for link in page.get("links") or []:
            destination = _documentation_link_destination(page_path, str(link))
            if destination is not None:
                pending_links.append((node_id, destination))
    for node_id, destination in pending_links:
        target = doc_targets.get(destination)
        if target is not None:
            doc_edges.append(_documentation_edge(node_id, target, "link"))
    doc_ids = set(doc_targets.values())
    kept_edges = []
    for edge in edges:
        if isinstance(edge, dict):
            source, target = edge.get("source"), edge.get("target")
            if _is_documentation_id(source) and (
                source not in doc_ids or edge.get("kind") in ("link", "contains")
            ):
                continue
            if _is_documentation_id(target) and target not in doc_ids:
                continue
        kept_edges.append(edge)
    graph["nodes"] = nodes
    graph[edge_key] = kept_edges + doc_edges
    graph_json.parent.mkdir(parents=True, exist_ok=True)
    graph_json.write_text(json.dumps(graph, indent=2) + "\n", encoding="utf-8")
    return graph
def _is_palace_directory(directory: Path) -> bool:
    if directory.name == "mempalace":
        return True
    return (directory / "sqlite_exact.sqlite3").is_file()
def _documentation_filing_path(directory: Path) -> Path:
    if _is_palace_directory(directory):
        return palace_documentation_path(directory)
    return directory / "documentation-pages.json"
def write_documentation_filing(directory: Path, indexed: dict) -> Path:
    """Record the pages a documentation mine files, including .mdx.
    Palace pages sit beside the palace. Graphify-out keeps its own filing.
    """
    legacy = directory / "documentation-pages.json"
    destination = _documentation_filing_path(directory)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination != legacy and legacy.is_file():
        legacy.unlink()
    destination.write_text(
        json.dumps(indexed, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return destination
def _apply_documentation_index(source: Path, *destinations: Path) -> dict:
    indexed = index_documentation(source)
    for destination in destinations:
        if destination.name == "graph.json":
            if indexed["pages"] or destination.is_file():
                merge_documentation_graph(destination, indexed)
        elif (
            indexed["pages"]
            or _documentation_filing_path(destination).is_file()
            or (destination / "documentation-pages.json").is_file()
        ):
            write_documentation_filing(destination, indexed)
    return indexed
def _indexed_revision(graph_out: Path) -> str | None:
    marker = _read_marker(graph_out)
    indexed = marker.get("indexed_revision") if isinstance(marker, dict) else None
    if isinstance(indexed, str) and len(indexed) == 40:
        return indexed
    return None
def _ancestor_revision(snapshot: Path, previous: str | None, revision: str) -> bool:
    """True when ``previous`` is an ancestor of ``revision``. Rewritten history is not."""
    if not previous or previous == revision:
        return False
    try:
        _git(snapshot, "merge-base", "--is-ancestor", previous, revision)
    except RuntimeError:
        return False
    return True
def _seed_existing_graph(existing: Path, produced: Path) -> bool:
    """Copy the last checkpoint so Graphify's own incremental extract can run."""
    graph = existing / "graph.json"
    manifest = existing / "manifest.json"
    if not graph.is_file() or graph.stat().st_size <= 2 or not manifest.is_file():
        return False
    produced.mkdir(parents=True, exist_ok=True)
    shutil.copy2(graph, produced / "graph.json")
    shutil.copy2(manifest, produced / "manifest.json")
    for doc_name in ("documentation-pages.json", "documentation-filing.json"):
        doc_file = existing / doc_name
        if doc_file.is_file():
            shutil.copy2(doc_file, produced / doc_name)
    cache = existing / "cache"
    if cache.is_dir():
        shutil.copytree(cache, produced / "cache", dirs_exist_ok=True)
    return True
_IGNORE_RULE_FILES = frozenset({".gitignore", ".graphifyignore", ".ignore"})
_DIFF_SCOPED_MAX_FILES = 200
def _norm_graph_rel(raw: str, strip_prefix: str = "") -> str:
    norm = str(raw or "").replace("\\", "/").strip()
    if strip_prefix and norm.startswith(strip_prefix):
        norm = norm[len(strip_prefix) :]
    while norm.startswith("./"):
        norm = norm[2:]
    return norm
def _graphify_git_diff_status(
    snapshot: Path,
    previous: str,
    revision: str,
) -> list[tuple[str, str, str | None]] | None:
    """Return ``(status, path, old_path)`` tuples between *previous* and *revision*, or None."""
    try:
        raw = _git(snapshot, "diff", "--name-status", f"{previous}..{revision}")
    except (RuntimeError, OSError):
        return None
    entries: list[tuple[str, str, str | None]] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0].strip()
        if status.startswith(("R", "C")) and len(parts) >= 3:
            entries.append((status, _norm_graph_rel(parts[2]), _norm_graph_rel(parts[1])))
        elif len(parts) >= 2:
            entries.append((status, _norm_graph_rel(parts[1]), None))
    return entries
def _manifest_file_count(manifest_path: Path) -> int:
    try:
        doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return 0
    if isinstance(doc, dict):
        files = doc.get("files")
        if isinstance(files, (dict, list)):
            return len(files)
        return len(doc)
    return 0
def _item_matches_paths(item: dict, touched: set[str], strip_prefix: str = "") -> bool:
    for key in ("source_file", "file", "path"):
        val = item.get(key)
        if isinstance(val, str) and _norm_graph_rel(val, strip_prefix) in touched:
            return True
    return False
def _merge_diff_graph(
    base_graph_path: Path,
    delta_graph_path: Path | None,
    touched_paths: set[str],
    diff_snapshot: Path | None = None,
) -> None:
    base = json.loads(base_graph_path.read_text(encoding="utf-8"))
    if not isinstance(base, dict):
        return
    edge_key = "links" if "links" in base and "edges" not in base else "edges"
    removed_ids: set = set()
    base_nodes: list = []
    for n in base.get("nodes") or []:
        if isinstance(n, dict) and _item_matches_paths(n, touched_paths):
            if n.get("id") is not None:
                removed_ids.add(n["id"])
        else:
            base_nodes.append(n)
    base_edges = [
        e for e in (base.get(edge_key) or [])
        if not (
            isinstance(e, dict)
            and (
                _item_matches_paths(e, touched_paths)
                or (removed_ids and (e.get("source") in removed_ids or e.get("target") in removed_ids))
            )
        )
    ]
    seen_ids = {n.get("id") for n in base_nodes if isinstance(n, dict) and n.get("id") is not None}
    if delta_graph_path is not None and delta_graph_path.is_file():
        delta = json.loads(delta_graph_path.read_text(encoding="utf-8"))
        strip_prefix = (diff_snapshot.as_posix().rstrip("/") + "/") if diff_snapshot is not None else ""
        if isinstance(delta, dict):
            for node in delta.get("nodes") or []:
                if not isinstance(node, dict):
                    continue
                if strip_prefix:
                    for key in ("source_file", "file", "path"):
                        if isinstance(node.get(key), str):
                            node[key] = _norm_graph_rel(node[key], strip_prefix)
                nid = node.get("id")
                if nid is not None and nid in seen_ids:
                    continue
                if nid is not None:
                    seen_ids.add(nid)
                base_nodes.append(node)
            delta_edge_key = "links" if "links" in delta and "edges" not in delta else "edges"
            for edge in delta.get(delta_edge_key) or []:
                if not isinstance(edge, dict):
                    continue
                if strip_prefix:
                    for key in ("source_file", "file", "path"):
                        if isinstance(edge.get(key), str):
                            edge[key] = _norm_graph_rel(edge[key], strip_prefix)
                base_edges.append(edge)
    base["nodes"] = base_nodes
    base[edge_key] = base_edges
    base_graph_path.write_text(json.dumps(base, indent=2) + "\n", encoding="utf-8")
def _merge_diff_manifest(
    base_manifest_path: Path,
    delta_manifest_path: Path | None,
    deleted_paths: set[str],
    diff_snapshot: Path | None = None,
) -> None:
    base = json.loads(base_manifest_path.read_text(encoding="utf-8"))
    if not isinstance(base, dict):
        return
    strip_prefix = (diff_snapshot.as_posix().rstrip("/") + "/") if diff_snapshot is not None else ""
    files_map = base.get("files") if isinstance(base.get("files"), dict) else base
    for dead in deleted_paths:
        files_map.pop(dead, None)
    if delta_manifest_path is not None and delta_manifest_path.is_file():
        delta = json.loads(delta_manifest_path.read_text(encoding="utf-8"))
        if isinstance(delta, dict):
            d_files = delta.get("files") if isinstance(delta.get("files"), dict) else delta
            for key, value in d_files.items():
                norm_k = _norm_graph_rel(key, strip_prefix)
                if norm_k not in deleted_paths:
                    files_map[norm_k] = value
    base_manifest_path.write_text(json.dumps(base, indent=2) + "\n", encoding="utf-8")
def _seed_incremental_graph(snapshot: Path, existing: Path, produced: Path, revision: str) -> bool:
    if not existing.exists():
        return False
    if not _ancestor_revision(snapshot, _indexed_revision(existing), revision):
        return False
    return _seed_existing_graph(existing, produced)
def _recorded_tool(name: str) -> str | None:
    """Installer-greenlit executable. A missing record is not a version failure."""
    try:
        from runtime.dependencies import resolve_greenlit_command
    except ImportError:
        return None
    try:
        return resolve_greenlit_command(name)
    except (OSError, ValueError):
        return None
def _store_tool(name: str) -> str:
    """Prefer the path the installer greenlit over an older copy on PATH."""
    recorded = _recorded_tool(name)
    if recorded:
        return recorded
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        for suffix in (".exe", ".cmd", ".bat"):
            found = shutil.which(name + suffix)
            if found:
                return found
    raise RuntimeError(
        f"{name} is not recorded by the installer and is not on PATH"
    )
def _store_argv(executable: str, args: list[str]) -> list[str]:
    """Cross-platform argv. Windows ``.cmd`` launchers need ``cmd /c``."""
    if os.name == "nt" and executable.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", executable, *args]
    return [executable, *args]
def _stderr_note(message: str, *, flush: bool = False) -> None:
    """An active installer reporter keeps the line on the step, not above the header."""
    reporter = getattr(sys.stderr, "_reporter", None)
    if reporter is not None and not callable(getattr(reporter, "detail", None)):
        reporter.detail = message
        trace = getattr(reporter, "trace", None)
        if callable(trace):
            trace(message)
        return
    print(message, file=sys.stderr, flush=flush)
def _refresh_graphify(
    cwd: Path,
    *,
    snapshot: Path,
    scratch: Path,
    revision: str,
    invoke: Runner,
) -> None:
    """Extract Graphify into the shared graphify-out for one detached snapshot.
    Stage beside the target so the extract and the publish stay on one filesystem.
    ``scratch`` remains the caller's cleanup directory and is not the extract out dir.
    """
    del scratch
    graphify = _store_tool("graphify")
    target = resolve_graph_out(cwd)
    staging = target.parent / ".graphify-staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    produced = staging / "graphify-out"
    try:
        previous = _indexed_revision(target)
        if (
            previous
            and previous == revision
            and (target / "graph.json").is_file()
            and (target / "graph.json").stat().st_size > 2
            and (target / "manifest.json").is_file()
        ):
            _stderr_note("stores: graphify incremental extract (empty diff fast-path)", flush=True)
            write_marker(target, store_revision(cwd))
            try:
                _write_brain_map(cwd, target, resolve_palace(cwd))
            except (OSError, RuntimeError, ValueError):
                pass
            return
        incremental = _seed_incremental_graph(snapshot, target, produced, revision)
        diff_entries = _graphify_git_diff_status(snapshot, previous, revision) if incremental and previous else None
        if incremental and diff_entries == []:
            _stderr_note("stores: graphify incremental extract (empty diff fast-path)", flush=True)
            write_marker(target, store_revision(cwd))
            try:
                _write_brain_map(cwd, target, resolve_palace(cwd))
            except (OSError, RuntimeError, ValueError):
                pass
            return
        changed_paths: set[str] = set()
        deleted_paths: set[str] = set()
        all_touched: set[str] = set()
        diff_scoped_ok = False
        if incremental and diff_entries is not None:
            for status, path_rel, old_rel in diff_entries:
                code = status[:1]
                if code == "D":
                    deleted_paths.add(path_rel)
                elif code == "R":
                    if old_rel:
                        deleted_paths.add(old_rel)
                    changed_paths.add(path_rel)
                elif code == "C":
                    changed_paths.add(path_rel)
                else:
                    changed_paths.add(path_rel)
            all_touched = changed_paths | deleted_paths
            manifest_count = _manifest_file_count(produced / "manifest.json")
            ignore_touched = any(Path(p).name in _IGNORE_RULE_FILES for p in all_touched)
            if (
                not ignore_touched
                and manifest_count > 0
                and len(all_touched) <= _DIFF_SCOPED_MAX_FILES
                and len(all_touched) * 4 <= manifest_count
            ):
                diff_scoped_ok = True
        ran_diff_scoped = False
        if diff_scoped_ok:
            if not changed_paths:
                _stderr_note(
                    f"stores: graphify incremental extract (diff-scoped, {len(deleted_paths)} deleted file(s))",
                    flush=True,
                )
                _merge_diff_graph(produced / "graph.json", None, all_touched)
                _merge_diff_manifest(produced / "manifest.json", None, deleted_paths)
                ran_diff_scoped = True
            else:
                diff_snap = staging / "diff-snapshot"
                diff_out_root = staging / "diff-out"
                copied = 0
                for rel in sorted(changed_paths):
                    src_file = snapshot / rel
                    if src_file.is_file() and not src_file.is_symlink():
                        dest_file = diff_snap / rel
                        dest_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_file, dest_file)
                        copied += 1
                if copied == 0:
                    _merge_diff_graph(produced / "graph.json", None, all_touched)
                    _merge_diff_manifest(produced / "manifest.json", None, deleted_paths)
                    ran_diff_scoped = True
                else:
                    _stderr_note(
                        f"stores: graphify incremental extract (diff-scoped, {copied} changed file(s))",
                        flush=True,
                    )
                    diff_args = ["extract", str(diff_snap), "--code-only", "--no-cluster", "--out", str(diff_out_root)]
                    _run(invoke, _store_argv(graphify, diff_args), diff_snap, progress_paths=[diff_out_root, staging])
                    delta_dir = diff_out_root / "graphify-out"
                    if (delta_dir / "graph.json").is_file() and (delta_dir / "manifest.json").is_file():
                        _merge_diff_graph(produced / "graph.json", delta_dir / "graph.json", all_touched, diff_snap)
                        _merge_diff_manifest(produced / "manifest.json", delta_dir / "manifest.json", deleted_paths, diff_snap)
                        ran_diff_scoped = True
        if not ran_diff_scoped:
            _stderr_note(
                f"stores: graphify {'incremental' if incremental else 'full'} extract",
                flush=True,
            )
            extract_args = ["extract", str(snapshot), "--code-only"]
            if incremental or os.environ.get("CHAOS_ENGINE_GRAPHIFY_NO_CLUSTER", "").strip() == "1":
                extract_args.append("--no-cluster")
            extract_args.extend(["--out", str(staging)])
            _run(invoke, _store_argv(graphify, extract_args), snapshot, progress_paths=[produced, staging])
            produced = staging / "graphify-out"
            if not (produced / "graph.json").is_file() or not (produced / "manifest.json").is_file():
                raise RuntimeError("graphify extract did not write graph.json and manifest.json")
        docs_changed = (not incremental) or diff_entries is None or any(p.lower().endswith(".md") for p in all_touched)
        if docs_changed or not (produced / "documentation-pages.json").is_file():
            _apply_documentation_index(snapshot, produced / "graph.json", produced)
        target.parent.mkdir(parents=True, exist_ok=True)
        backup = target.with_name("." + target.name + ".replacing")
        harness = Path(__file__).resolve().parents[1]
        if harness.name != "harness":
            harness = Path(__file__).resolve().parents[2]
        if str(harness) not in sys.path:
            sys.path.insert(0, str(harness))
        from runtime.win_fs import safe_replace, safe_rmtree
        if backup.exists():
            safe_rmtree(backup)
        if target.exists():
            safe_replace(target, backup)
        try:
            shutil.move(str(produced), str(target))
            write_marker(target, store_revision(cwd))
        except (OSError, RuntimeError):
            if target.exists():
                safe_rmtree(target)
            if backup.exists():
                safe_replace(backup, target)
            raise
        if backup.exists():
            safe_rmtree(backup)
        try:
            _write_brain_map(cwd, target, resolve_palace(cwd))
        except (OSError, RuntimeError, ValueError):
            pass
    finally:
        shutil.rmtree(staging, ignore_errors=True)
def _stores_state_dir(cwd: Path) -> Path:
    try:
        from runtime.user_paths import workspace_state_dir
        return workspace_state_dir(cwd)
    except Exception:
        return Path(cwd) / ".chaos-engine-state"
def _bound_brain_line(value: str, limit: int = 220) -> str:
    raw = value.encode("utf-8")
    if len(raw) <= limit:
        return value
    clipped = raw[: max(1, limit - 3)].decode("utf-8", errors="ignore").rstrip(", ")
    return f"{clipped}..."
def _write_brain_map(cwd: Path, graph_out: Path, palace: Path) -> Path:
    """Compact god-node and room card. Never larger than 600 bytes."""
    nodes: list[dict] = []
    graph_file = graph_out / "graph.json"
    if graph_file.is_file() and not graph_file.is_symlink():
        try:
            payload = json.loads(graph_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            payload = {}
        raw_nodes = payload.get("nodes") if isinstance(payload, dict) else None
        raw_edges = (payload.get("edges") or payload.get("links")) if isinstance(payload, dict) else None
        degree: dict[str, int] = {}
        for edge in raw_edges or []:
            if not isinstance(edge, dict):
                continue
            for key in ("source", "target"):
                name = str(edge.get(key) or "")
                if name:
                    degree[name] = degree.get(name, 0) + 1
        ranked = sorted(degree, key=lambda name: (-degree[name], name))[:6]
        communities: list[str] = []
        for node in raw_nodes or []:
            if isinstance(node, dict):
                label = str(node.get("community") or node.get("label") or "")
                if label and label not in communities:
                    communities.append(label)
            if len(communities) >= 6:
                break
        nodes = [{"id": name} for name in ranked]
    else:
        communities = []
    kg_count = 0
    database = palace / "knowledge_graph.sqlite3"
    if database.is_file() and not database.is_symlink():
        try:
            connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
            try:
                kg_count = int(connection.execute("SELECT COUNT(*) FROM triples").fetchone()[0])
            finally:
                connection.close()
        except sqlite3.Error:
            kg_count = 0
    god = _bound_brain_line(", ".join(item["id"] for item in nodes) or "none", 220)
    rooms = _bound_brain_line(", ".join(communities) or "none", 220)
    body = f"# Brain map\ngod: {god}\nrooms: {rooms}\nkg: {kg_count}\n"
    raw = body.encode("utf-8")
    if len(raw) > 600:
        raw = raw[:600]
        cut = raw.rfind(b"\n")
        if cut > 0:
            raw = raw[: cut + 1]
    destination = _stores_state_dir(cwd) / "brain-map.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(raw)
    return destination
def maybe_spawn_worktree_graph_delta(cwd: Path, changed_paths: list[str]) -> str:
    """Debounced AST-only note. A live refresh keeps the stores lock."""
    kept = [path for path in changed_paths if path and not str(path).startswith("harness/")][:25]
    if not kept:
        return "skipped"
    state = _stores_state_dir(cwd)
    state.mkdir(parents=True, exist_ok=True)
    stamp = state / "graph-delta.stamp"
    try:
        if stamp.is_file() and (time.time() - stamp.stat().st_mtime) < 15:
            return "debounced"
        _write_worktree_graph_delta(cwd, kept)
        stamp.write_text("\n".join(kept) + "\n", encoding="utf-8")
    except OSError:
        return "skipped"
    return "queued"
def store_snapshot_path(common: Path) -> Path:
    """Stable detached checkout. MemPalace keys drawers by absolute path."""
    return common / "chaos-engine" / STORE_SNAPSHOT
def _snapshot_dirty(snapshot: Path) -> bool:
    return bool(_git(snapshot, "status", "--porcelain"))
def _has_symlink_ancestor(path: Path, stop: Path) -> bool:
    """True when *path* or any parent up to *stop* is a symlink."""
    cur = path
    while True:
        try:
            if cur.is_symlink():
                return True
        except OSError:
            return True
        if cur == stop or cur.parent == cur:
            break
        cur = cur.parent
    return False
def _snapshot_lock_paths(common: Path, snapshot: Path) -> list[tuple[Path, Path]]:
    """Candidate (lock_path, stop_dir) pairs for the reused snapshot worktree."""
    candidates: list[tuple[Path, Path]] = [(common / "worktrees" / STORE_SNAPSHOT / "index.lock", common)]
    dot_git = snapshot / ".git"
    try:
        common_resolved = common.resolve()
        snapshot_resolved = snapshot.resolve()
        if not _has_symlink_ancestor(dot_git, snapshot):
            if dot_git.is_dir():
                candidates.append((dot_git / "index.lock", snapshot))
            elif dot_git.is_file():
                for line in dot_git.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.startswith("gitdir:"):
                        raw = line.split(":", 1)[1].strip()
                        raw_path = Path(raw)
                        gitdir = (raw_path if raw_path.is_absolute() else (snapshot / raw_path)).resolve()
                        if gitdir.is_relative_to(common_resolved):
                            rel = gitdir.relative_to(common_resolved)
                            candidates.append((common / rel / "index.lock", common))
                        elif gitdir.is_relative_to(snapshot_resolved):
                            rel = gitdir.relative_to(snapshot_resolved)
                            candidates.append((snapshot / rel / "index.lock", snapshot))
                        break
    except OSError:
        pass
    deduped: list[tuple[Path, Path]] = []
    seen: set[Path] = set()
    for item, stop in candidates:
        if item not in seen:
            seen.add(item)
            deduped.append((item, stop))
    return deduped
def _live_git_holds_snapshot(snapshot: Path, lock_path: Path) -> bool:
    """True when a live git process (not self) references the snapshot worktree/lock."""
    targets = {STORE_SNAPSHOT, str(snapshot), str(lock_path.parent)}
    self_pid = os.getpid()
    proc = Path("/proc")
    if proc.is_dir():
        for entry in proc.iterdir():
            name = entry.name
            if not name.isdigit() or int(name) == self_pid:
                continue
            try:
                raw = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            if not raw:
                continue
            argv = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
            if not argv:
                continue
            exe = Path(argv[0]).name.casefold()
            if exe not in {"git", "git.exe"}:
                continue
            joined = " ".join(argv)
            if any(tok in joined for tok in targets):
                return True
            try:
                cwd_link = os.readlink(entry / "cwd")
                if any(tok in cwd_link for tok in targets):
                    return True
            except OSError:
                pass
        return False
    if os.name != "nt" and shutil.which("ps"):
        try:
            proc_res = subprocess.run(
                ["ps", "-ax", "-o", "pid=,args="],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if proc_res.returncode == 0:
                for row in proc_res.stdout.splitlines():
                    stripped = row.strip()
                    if not stripped:
                        continue
                    parts = stripped.split(None, 1)
                    if len(parts) < 2 or not parts[0].isdigit() or int(parts[0]) == self_pid:
                        continue
                    cmd = parts[1]
                    if re.search(r"(?:^|[/\\])git(?:\.exe)?(?:\s|$)", cmd, re.IGNORECASE) and any(
                        tok in cmd for tok in targets
                    ):
                        return True
        except (OSError, subprocess.SubprocessError):
            pass
    return False
def _prune_orphaned_snapshot_locks(common: Path, snapshot: Path) -> list[Path]:
    """Safely remove orphaned snapshot index.lock files under refresh_lock (#771)."""
    import stat
    removed: list[Path] = []
    for lock_path, stop in _snapshot_lock_paths(common, snapshot):
        if _has_symlink_ancestor(lock_path, stop):
            continue
        try:
            st = os.lstat(lock_path)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        if _live_git_holds_snapshot(snapshot, lock_path):
            continue
        try:
            lock_path.unlink(missing_ok=True)
            removed.append(lock_path)
        except OSError:
            continue
    return removed
def cleanup_store_snapshot(cwd: Path, common: Path) -> bool:
    """Remove and prune the detached ``store-snapshot`` worktree cleanly."""
    snapshot = store_snapshot_path(common)
    removed = False
    if snapshot.exists() or snapshot.is_symlink():
        try:
            _git(cwd, "worktree", "remove", "--force", str(snapshot))
            removed = True
        except RuntimeError:
            if snapshot.is_symlink():
                try:
                    snapshot.unlink(missing_ok=True)
                    removed = True
                except OSError:
                    pass
            elif snapshot.exists():
                shutil.rmtree(snapshot, ignore_errors=True)
                removed = True
    try:
        _git(cwd, "worktree", "prune")
    except RuntimeError:
        pass
    return removed
def filesystem_content_hash(root: Path, *, max_files: int = 20000) -> str:
    """Deterministic SHA-256 fallback over regular non-hidden workspace files (#1211)."""
    base = Path(root).resolve()
    h = hashlib.sha256()
    seen = 0
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in {".git", "__pycache__", "node_modules", ".chaos-engine-state"})
        for fname in sorted(filenames):
            if seen >= max_files:
                return h.hexdigest()
            fpath = Path(dirpath) / fname
            if fpath.is_symlink() or not fpath.is_file():
                continue
            try:
                rel = fpath.relative_to(base).as_posix()
                st = fpath.stat()
                h.update(f"{rel}\0{st.st_size}\0{st.st_mtime_ns}\n".encode("utf-8", errors="replace"))
                seen += 1
            except OSError:
                continue
    return h.hexdigest()
def safe_git_tree_hash(cwd: Path, rev: str = "HEAD") -> str:
    """Resolve tree hash via git read-tree/ls-tree, falling back cleanly to filesystem hash (#1211)."""
    try:
        out = _git(cwd, "ls-tree", f"{rev}^{{tree}}")
        if out.strip():
            return hashlib.sha256(out.encode("utf-8", errors="replace")).hexdigest()
    except RuntimeError:
        pass
    return filesystem_content_hash(cwd)
def _is_tree_read_error(exc: Exception) -> bool:
    low = str(exc).casefold()
    return "unable to read tree" in low or "read-tree" in low or "ls-tree" in low
def ensure_store_snapshot(cwd: Path, common: Path, revision: str) -> Path:
    """Check out ``revision`` in the one reused snapshot.
    A fresh temporary directory on every refresh gives every file a new
    absolute path. MemPalace's unchanged-file skip then never matches, and
    each refresh re-embeds the whole tree. Reusing this path keeps mtimes
    for files git did not change.
    """
    snapshot = store_snapshot_path(common)
    _prune_orphaned_snapshot_locks(common, snapshot)
    rev = str(revision or "").strip()
    if not rev or rev.startswith("-"):
        raise RuntimeError("invalid store revision")
    is_full_hex = len(rev) == 40 and all(c in "0123456789abcdefABCDEF" for c in rev)
    commit_rev = rev if (is_full_hex or rev.endswith("^{commit}")) else f"{rev}^{{commit}}"
    try:
        target_sha = rev.lower() if is_full_hex else _git(cwd, "rev-parse", "--verify", commit_rev)
    except RuntimeError as exc:
        if _is_tree_read_error(exc):
            _stderr_note(f"stores: tree-read fallback to filesystem hash ({filesystem_content_hash(cwd)[:12]})")
            return cwd
        raise
    if (snapshot / ".git").exists():
        current = _git(snapshot, "rev-parse", "HEAD")
        if current != target_sha or _snapshot_dirty(snapshot):
            try:
                _git(snapshot, "checkout", "--force", "--detach", target_sha)
            except RuntimeError as exc:
                _stderr_note(f"stores: snapshot checkout failed for {target_sha[:12]}: {str(exc).splitlines()[0][:160]}")
                if _is_tree_read_error(exc):
                    _stderr_note(f"stores: tree-read fallback to filesystem hash ({filesystem_content_hash(cwd)[:12]})")
                    return cwd
                raise
            _git(snapshot, "clean", "-fdq")
        return snapshot
    if snapshot.exists():
        shutil.rmtree(snapshot)
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    try:
        _git(cwd, "worktree", "add", "--detach", str(snapshot), target_sha)
    except RuntimeError as exc:
        if _is_tree_read_error(exc):
            _stderr_note(f"stores: tree-read fallback to filesystem hash ({filesystem_content_hash(cwd)[:12]})")
            return cwd
        _stderr_note(f"stores: worktree add failed for {target_sha[:12]}: {str(exc).splitlines()[0][:160]}; pruning and retrying")
        _git(cwd, "worktree", "prune")
        if snapshot.exists():
            shutil.rmtree(snapshot)
        try:
            _git(cwd, "worktree", "add", "--detach", str(snapshot), target_sha)
        except RuntimeError as retry_exc:
            _stderr_note(f"stores: worktree add retry failed for {target_sha[:12]}: {str(retry_exc).splitlines()[0][:160]}")
            if _is_tree_read_error(retry_exc):
                return cwd
            raise
    return snapshot
def incremental_mine_paths(snapshot: Path, previous: str | None, revision: str) -> list[str] | None:
    """
    Files added or modified since ``previous``, or None when a full mine is required.
    Full mine only when there is no stamped revision or it is not an ancestor of
    ``revision`` (missing index stamp / rewritten history). Corrupt or format-changed
    indexes are decided by ``mempalace_mine_decision`` on the project-mine path.
    """
    if previous is None:
        return None
    if previous == revision:
        return []
    try:
        _git(snapshot, "merge-base", "--is-ancestor", previous, revision)
        changed = _git(
            snapshot,
            "-c",
            "core.quotepath=false",
            "diff",
            "--name-only",
            "--diff-filter=AMR",
            previous,
            revision,
        )
    except RuntimeError:
        return None
    return [line for line in changed.splitlines() if line.strip()]
def confine_rules(paths: list[str]) -> list[str]:
    """Anchored ignore rules that keep exactly ``paths``, honoured by git and MemPalace.
    A wildcard ``!*/`` makes MemPalace un-ignore every file under every directory, turning an
    incremental mine into a full walk; so open each ancestor directory explicitly instead.
    """
    folders = sorted({"/".join(path.split("/")[:depth]) for path in paths
                      for depth in range(1, path.count("/") + 1)},
                     key=lambda folder: (folder.count("/"), folder))
    rules = ["/*"]
    for folder in folders:
        rules += [f"!/{folder}/", f"/{folder}/*"]
    return rules + [f"!/{path}" for path in paths]
def _mine_only(
    snapshot: Path,
    paths: list[str],
    invoke: Runner,
    mine: list[str],
    *,
    progress_paths: list[Path] | None = None,
) -> None:
    """Mine just ``paths``: a temporary root ``.gitignore`` hides every other file from the miner.
    Files stay on disk with their mtimes, so a later full mine still skips them. The original
    ``.gitignore`` (bytes and mtime) is restored even when the mine fails.
    """
    ignore = snapshot / ".gitignore"
    original = ignore.read_bytes() if ignore.is_file() else None
    stat = ignore.stat() if original is not None else None
    ignore.write_text("\n".join(confine_rules(paths)) + "\n", encoding="utf-8")
    try:
        _run(invoke, mine, snapshot, progress_paths=progress_paths)
    finally:
        if original is None:
            ignore.unlink(missing_ok=True)
        else:
            ignore.write_bytes(original)
            os.utime(ignore, ns=(stat.st_atime_ns, stat.st_mtime_ns))
def _fs_path(value: object) -> Path:
    """Real path. Path() follows os.name, so a POSIX host patched to nt builds WindowsPath."""
    import pathlib
    text = os.fspath(value) if isinstance(value, (str, pathlib.PurePath)) else str(value)
    if os.name == "nt":
        try:
            pathlib.WindowsPath(text)
        except NotImplementedError:
            return pathlib.PosixPath(text)
    return pathlib.Path(text)
def _structural_mine_python(launcher: Path) -> Path | None:
    """Sibling or uv-tool interpreter. Checked before the shebang, including Windows .exe."""
    launcher = _fs_path(launcher)
    package = launcher.parent.parent if launcher.parent.name in {"Scripts", "bin"} else launcher.parent
    candidates = [
        launcher.with_name("python.exe"),
        launcher.with_name("python"),
        package / "Scripts" / "python.exe",
        package / "bin" / "python",
        package / "Scripts" / "python",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None
def fast_mine_prefix(mempalace: str) -> list[str]:
    """Run the mine through ``mempalace_fast_mine.py`` under MemPalace's interpreter (4.8x faster writes).
    A structural interpreter (uv tool tree, including paths with spaces) wins over the shebang.
    Without either, the plain CLI runs.
    """
    shim = _fs_path(__file__).resolve().with_name("mempalace_fast_mine.py")
    launcher = _fs_path(mempalace)
    structural = _structural_mine_python(launcher)
    if shim.is_file() and structural is not None:
        return [str(structural), str(shim)]
    try:
        first = launcher.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
    except (OSError, IndexError):
        return [mempalace]
    interpreter = first[2:].strip() if first.startswith("#!") else ""
    if not shim.is_file() or not interpreter or not _fs_path(interpreter).is_file():
        return [mempalace]
    return [interpreter, str(shim)]
_HARNESS_EXCLUDES = (
    "chaos-engine/",
    ".chaos-engine/",
    "scripts/ci/harness_pr_gate.py",
    "tests/scripts/test_ce_*.py",
)
def mine_harness_excludes() -> tuple[str, ...]:
    """Product-mine gitignore lines, including the nine host trees."""
    return (*_HARNESS_EXCLUDES, *HOST_EXCLUDE_PREFIXES)
def _corpus_split():
    import importlib.util
    split_path = Path(__file__).resolve().with_name("corpus_split.py")
    split = _ce_load_module("chaos_engine_corpus_split_mine", split_path)
    return split
def _snapshot_files(snapshot: Path) -> list[str]:
    found: list[str] = []
    for path in snapshot.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(snapshot).as_posix()
        if rel == ".git" or rel.startswith(".git/"):
            continue
        found.append(rel)
    return found
def _restore_gitignore(ignore: Path, original: bytes | None, stat: os.stat_result | None) -> None:
    if original is None:
        ignore.unlink(missing_ok=True)
        return
    ignore.write_bytes(original)
    if stat is not None:
        os.utime(ignore, ns=(stat.st_atime_ns, stat.st_mtime_ns))
def _mine_with_collection(
    split,
    collection: str | None,
    invoke,
    mine: list[str],
    snapshot: Path,
    group: list[str] | None,
    *,
    progress_paths: list[Path] | None = None,
) -> None:
    previous = os.environ.get(split.COLLECTION_ENV)
    if collection:
        os.environ[split.COLLECTION_ENV] = collection
    try:
        if group is None:
            _run(invoke, mine, snapshot, progress_paths=progress_paths)
        else:
            _mine_only(snapshot, group, invoke, mine, progress_paths=progress_paths)
    finally:
        if collection:
            if previous is None:
                os.environ.pop(split.COLLECTION_ENV, None)
            else:
                os.environ[split.COLLECTION_ENV] = previous
def _mine_full_tree(
    snapshot: Path,
    invoke,
    mine: list[str],
    *,
    progress_paths: list[Path] | None = None,
) -> None:
    """Mine product files on the drawers default, then harness files into their collection.
    A non-git tree is one mine. Rewriting a live ``.gitignore`` is a git-only confine.
    """
    if not (snapshot / ".git").exists():
        _run(invoke, mine, snapshot, progress_paths=progress_paths)
        return
    split = _corpus_split()
    harness = [path for path in _snapshot_files(snapshot) if split.is_harness_path(path)]
    if not harness:
        _run(invoke, mine, snapshot, progress_paths=progress_paths)
        return
    ignore = snapshot / ".gitignore"
    original = ignore.read_bytes() if ignore.is_file() else None
    stat = ignore.stat() if original is not None else None
    body = bytearray(original or b"")
    if body and not body.endswith(b"\n"):
        body += b"\n"
    body += ("\n".join(mine_harness_excludes()) + "\n").encode("utf-8")
    try:
        ignore.write_bytes(body)
        _run(invoke, mine, snapshot, progress_paths=progress_paths)
    finally:
        _restore_gitignore(ignore, original, stat)
    _mine_with_collection(split, split.HARNESS_COLLECTION, invoke, mine, snapshot, harness, progress_paths=progress_paths)
def _refresh_mempalace(
    cwd: Path,
    *,
    snapshot: Path,
    primary: Path,
    revision: str,
    invoke: Runner,
) -> None:
    """Mine the stable snapshot, drop deleted files, and stamp the revision."""
    _prune_palace_drawers(cwd)
    mempalace = _store_tool("mempalace")
    palace = resolve_palace(cwd)
    palace_watch = [
        palace / "sqlite_exact.sqlite3",
        palace / "sqlite_exact.sqlite3-wal",
        palace / "sqlite_exact.sqlite3-shm",
        palace / "sqlite_exact.sqlite3-journal",
        palace / "chroma.sqlite3",
    ]
    prefix = fast_mine_prefix(mempalace)
    mine_args = [
        "--palace",
        str(palace),
        "--backend",
        mempalace_backend_flag(palace),
        "mine",
        str(snapshot),
        "--agent",
        "chaos-engine-stores",
    ]
    mine = (
        _store_argv(prefix[0], [*prefix[1:], *mine_args])
        if len(prefix) == 1
        else [*prefix, *mine_args]
    )
    wing = read_wing(snapshot) or read_wing(primary)
    if wing:
        mine.extend(["--wing", wing])
    paths = incremental_mine_paths(snapshot, palace_indexed_revision(palace), revision)
    scope = "full tree" if paths is None else f"incremental, {len(paths)} changed file(s)"
    _stderr_note(f"stores: mempalace mine ({scope}) at {revision[:12]}", flush=True)
    if paths is None:
        _mine_full_tree(snapshot, invoke, mine, progress_paths=palace_watch)
    elif paths:
        split = _corpus_split()
        for collection, group in split.mempalace_mine_groups(paths):
            if not group:
                continue
            _mine_with_collection(split, collection, invoke, mine, snapshot, group, progress_paths=palace_watch)
    sync = _store_argv(
        mempalace,
        [
            "--palace",
            str(palace),
            "--backend",
            mempalace_backend_flag(palace),
            "sync",
            "--apply",
        ],
    )
    if wing:
        sync.extend(["--wing", wing])
    sync.append(str(snapshot))
    _run(invoke, sync, snapshot, progress_paths=palace_watch)
    _apply_documentation_index(snapshot, palace)
    write_palace_marker(palace, store_revision(cwd))
_SUPPORTED_COMPONENTS = frozenset({"graphify", "mempalace", "memory"})
def _default_branch_name_for_sync(cwd: Path) -> str:
    try:
        symbolic = _git(cwd, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    except RuntimeError:
        symbolic = ""
    prefix = "refs/remotes/origin/"
    if symbolic.startswith(prefix):
        return symbolic[len(prefix) :]
    for candidate in DEFAULT_BRANCH_FALLBACKS:
        try:
            _git(cwd, "rev-parse", "--verify", "--quiet", f"{prefix}{candidate}")
            return candidate
        except RuntimeError:
            continue
    return DEFAULT_BRANCH_FALLBACKS[0]
def _ensure_default_branch_synced(cwd: Path) -> None:
    """Fetch origin and fast-forward local default branch before refreshing stores (#488)."""
    try:
        remotes = _git(cwd, "remote").splitlines()
    except RuntimeError:
        return
    if "origin" not in {item.strip() for item in remotes if item.strip()}:
        return
    primary = resolve_primary_root(cwd)
    branch = _default_branch_name_for_sync(primary)
    try:
        _git(primary, "fetch", "origin", branch)
    except RuntimeError as exc:
        raise RuntimeError(
            f"stores refresh could not fetch origin/{branch}: {exc}. "
            f"fix-next: git fetch origin {branch}\ngit merge --ff-only origin/{branch}"
        ) from exc
    try:
        current_branch = _git(primary, "rev-parse", "--abbrev-ref", "HEAD")
    except RuntimeError:
        return
    if current_branch != branch:
        return
    try:
        behind = _git(primary, "rev-list", "--count", f"HEAD..origin/{branch}")
    except RuntimeError:
        return
    if behind in {"", "0"}:
        return
    dirty = _git(primary, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        raise RuntimeError(
            f"local {branch} is behind origin/{branch} by {behind} commit(s) and primary checkout has local changes preventing fast-forward. "
            f"fix-next: commit or clean local changes in {primary}, then run:\n"
            f"git fetch origin {branch}\ngit merge --ff-only origin/{branch}"
        )
    try:
        _git(primary, "merge", "--ff-only", f"origin/{branch}")
    except RuntimeError as exc:
        raise RuntimeError(
            f"local {branch} could not fast-forward to origin/{branch}: {exc}. "
            f"fix-next: git fetch origin {branch}\ngit merge --ff-only origin/{branch}"
        ) from exc
def _refresh_memory(
    cwd: Path,
    *,
    primary: Path,
    common: Path | None,
    revision: str,
    invoke: Runner,
    explicit: bool = False,
) -> None:
    """Run ``memory sync`` at the primary checkout and stamp the revision (#488)."""
    if not (primary / ".memory" / "config.json").is_file():
        if explicit:
            raise RuntimeError(".memory/config.json is missing; run `memory init` first")
        return
    try:
        memory = _store_tool("memory")
    except RuntimeError:
        if explicit:
            raise
        _stderr_note("stores: memory skipped (memory CLI not provisioned)", flush=True)
        return
    _stderr_note(f"stores: memory sync at {revision[:12]}", flush=True)
    _run(invoke, _store_argv(memory, ["sync"]), primary)
    state_root = common if common is not None else (primary / ".chaos-engine-state")
    write_memory_marker(state_root, store_revision(cwd) if common is not None else revision)
def _is_multi_repo_parent(root: Path) -> bool:
    """True when a non-git directory directly contains >= 2 non-hidden git checkouts."""
    count = 0
    try:
        entries = list(root.iterdir())
    except OSError:
        return False
    for child in entries:
        if child.name.startswith("."):
            continue
        try:
            if child.is_dir() and (child / ".git").exists():
                count += 1
                if count >= 2:
                    return True
        except OSError:
            continue
    return False
def refresh(
    cwd: Path,
    *,
    if_stale: bool = False,
    components: frozenset[str] | set[str] | None = None,
    runner: Runner | None = None,
    sync_origin: bool = True,
) -> int:
    """Pull origin default branch when applicable, then index shared stores (#488).
    Allowed from any worktree. Fast-forwards clean primary default branch to
    ``origin/<default>`` when an ``origin`` remote exists. A store already
    indexed at that tip is left alone.
    """
    if not isinstance(if_stale, bool):
        raise RuntimeError("if_stale must be a bool")
    if local_model_generating():
        _stderr_note("stores: deferred while the local model is generating")
        return 0
    explicit_components = components is not None
    selected = frozenset(components or _SUPPORTED_COMPONENTS)
    unknown = selected - _SUPPORTED_COMPONENTS
    if unknown:
        raise RuntimeError(f"unsupported store component: {sorted(unknown)[0]}")
    if _git_metadata_husk(Path(cwd)):
        return 0
    common = resolve_common_dir(cwd)
    if common is None and not is_git_work_tree(cwd):
        live = Path(cwd).resolve()
        if _is_multi_repo_parent(live):
            _stderr_note(
                f"stores: refusing to index multi-repo parent `{live}`; pass --project <repo>",
                flush=True,
            )
            return 0
        def _pending(name: str) -> bool:
            return name in selected and not _component_current(cwd, name)
        if not any(_pending(name) for name in ("graphify", "mempalace", "memory")):
            return 0
        invoke = runner or subprocess.run
        wall_cap = store_if_stale_wall_seconds() if if_stale else None
        deadline = (time.monotonic() + wall_cap) if (if_stale and wall_cap is not None) else None
        wall_tok = _ACTIVE_WALL_CAP.set(
            (wall_cap, wall_cap is None, deadline) if if_stale else None
        )
        try:
            rev = project_content_revision(cwd)
            if _pending("graphify"):
                scratch = Path(tempfile.mkdtemp(prefix="chaos-engine-graphify-"))
                try:
                    _refresh_graphify(
                        cwd,
                        snapshot=live,
                        scratch=scratch,
                        revision=rev,
                        invoke=invoke,
                    )
                finally:
                    shutil.rmtree(scratch, ignore_errors=True)
            if _pending("mempalace"):
                _refresh_mempalace(
                    cwd,
                    snapshot=live,
                    primary=live,
                    revision=rev,
                    invoke=invoke,
                )
            if _pending("memory") or (explicit_components and "memory" in selected):
                _refresh_memory(
                    cwd,
                    primary=live,
                    common=None,
                    revision=rev,
                    invoke=invoke,
                    explicit=explicit_components,
                )
        finally:
            _ACTIVE_WALL_CAP.reset(wall_tok)
        return 0
    if common is None:
        raise RuntimeError("store refresh requires a git repository")
    if sync_origin and os.environ.get("CHAOS_ENGINE_OFFLINE") != "1":
        try:
            _ensure_default_branch_synced(cwd)
        except RuntimeError as exc:
            if not if_stale or "could not fetch origin/" not in str(exc):
                raise
            _stderr_note(f"stores: origin fetch skipped ({exc}); indexing local default branch", flush=True)
    def current() -> bool:
        return all(_component_current(cwd, name) for name in selected)
    if current() and not (explicit_components and "memory" in selected):
        return 0
    revision = default_branch_commit(cwd)
    invoke = runner or subprocess.run
    try:
        with refresh_lock(common):
            if current() and not (explicit_components and "memory" in selected):
                return 0
            primary = resolve_primary_root(cwd)
            wall_cap = store_if_stale_wall_seconds() if if_stale else None
            deadline = (time.monotonic() + wall_cap) if (if_stale and wall_cap is not None) else None
            wall_tok = _ACTIVE_WALL_CAP.set(
                (wall_cap, wall_cap is None, deadline) if if_stale else None
            )
            try:
                snapshot = ensure_store_snapshot(cwd, common, revision)
                if "graphify" in selected and not _component_current(cwd, "graphify"):
                    scratch = Path(tempfile.mkdtemp(prefix="chaos-engine-graphify-"))
                    try:
                        _refresh_graphify(
                            cwd,
                            snapshot=snapshot,
                            scratch=scratch,
                            revision=revision,
                            invoke=invoke,
                        )
                    finally:
                        shutil.rmtree(scratch, ignore_errors=True)
                if "mempalace" in selected and not _component_current(cwd, "mempalace"):
                    _refresh_mempalace(
                        cwd,
                        snapshot=snapshot,
                        primary=primary,
                        revision=revision,
                        invoke=invoke,
                    )
                if "memory" in selected and (not _component_current(cwd, "memory") or explicit_components):
                    _refresh_memory(
                        cwd,
                        primary=primary,
                        common=common,
                        revision=revision,
                        invoke=invoke,
                        explicit=explicit_components,
                    )
            except (subprocess.TimeoutExpired, KeyboardInterrupt, SystemExit):
                cleanup_store_snapshot(cwd, common)
                raise
            finally:
                _ACTIVE_WALL_CAP.reset(wall_tok)
    except RefreshBusy:
        if not if_stale:
            raise
        (common / "chaos-engine" / ATTEMPT_STAMP).unlink(missing_ok=True)
        print("stores: refresh already running in another process; skipped", file=sys.stderr)
    except Exception:
        if if_stale:
            _note_if_stale_failure(common, revision)
        raise
    return 0
def _note_if_stale_failure(common: Path, revision: str) -> None:
    """Record one failed --if-stale attempt. A second failure stops retries (#534)."""
    stamp = common / "chaos-engine" / ATTEMPT_STAMP
    try:
        current = stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else ""
    except OSError:
        return
    parts = current.split()
    if parts and parts[0] == revision and "failed" in parts:
        return
    count = 1
    if parts and parts[0] == revision and len(parts) >= 2 and parts[1].isdigit():
        count = int(parts[1])
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(f"{revision} failed {count}\n", encoding="utf-8")
    except OSError:
        return
def _spawn_blocked(text: str, requested: str) -> bool:
    """True when this tip is in flight or its one retry already failed."""
    parts = text.split()
    if not parts or parts[0] != requested:
        return False
    if "failed" not in parts:
        return True
    try:
        count = int(parts[parts.index("failed") + 1])
    except (ValueError, IndexError):
        count = 1
    return count >= 2
def _next_attempt_label(text: str, requested: str) -> str:
    parts = text.split()
    if parts and parts[0] == requested and "failed" in parts:
        return f"{requested} 2\n"
    return requested + "\n"
def _refresh_already_running(common: Path) -> bool:
    try:
        with refresh_lock(common):
            return False
    except RefreshBusy:
        return True
def _spawn_enabled() -> bool:
    """Explicit refresh wins. A repo-guarded test run does not spawn (#6249)."""
    if os.environ.get("CHAOS_ENGINE_TEST_REPO_GUARD", "").strip():
        flag = os.environ.get("CHAOS_ENGINE_STORE_REFRESH", "")
        return flag.strip().casefold() in {"1", "true", "yes", "on"}
    flag = os.environ.get("CHAOS_ENGINE_STORE_REFRESH")
    if flag is not None:
        return flag.strip().casefold() not in {"", "0", "false", "no", "off"}
    argv = " ".join(sys.argv)
    return not any(token in argv for token in ("unittest", "pytest", "tests/scripts", "/tests/"))
def _spawn_stores_current(cwd: Path) -> bool:
    """Graph and palace, plus Memory when ``.memory/config.json`` exists (#534)."""
    if not (_component_current(cwd, "graphify") and _component_current(cwd, "mempalace")):
        return False
    primary = resolve_primary_root(cwd)
    if (primary / ".memory" / "config.json").is_file():
        return _component_current(cwd, "memory")
    return True
def local_model_generating(slots: dict | None = None) -> bool:
    """True when a fixture says a local slot has ``is_processing`` set."""
    if slots is None:
        raw = os.environ.get("CHAOS_ENGINE_MODEL_SLOTS", "").strip()
        if not raw:
            return False
        if raw.startswith("{"):
            try:
                loaded = json.loads(raw)
            except json.JSONDecodeError:
                return False
        else:
            try:
                loaded = json.loads(Path(raw).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return False
        slots = loaded if isinstance(loaded, dict) else None
    if not isinstance(slots, dict):
        return False
    rows = slots.get("slots")
    if not isinstance(rows, list):
        return False
    return any(isinstance(row, dict) and row.get("is_processing") for row in rows)
def refresh_priority_argv(command: list[str]) -> list[str]:
    """nice 19, ionice idle class 3, and at most two cores. Skip a tool the OS lacks."""
    if os.name == "nt":
        return list(command)
    prefix: list[str] = []
    if shutil.which("nice"):
        prefix.extend(["nice", "-n", "19"])
    if shutil.which("ionice"):
        prefix.extend(["ionice", "-c", "3"])
    if shutil.which("taskset"):
        prefix.extend(["taskset", "-c", "0,1"])
    return [*prefix, *command]
def maybe_spawn_refresh(cwd: Path, *, popen: Callable[..., object] = subprocess.Popen) -> str:
    """Start one detached refresh when the shared store is behind the local tip.
    The stamp is the revision already attempted, not a calendar day. A later
    default-branch commit spawns again. The same tip does not spawn again while
    that attempt is in flight. A failed ``--if-stale`` attempt may retry once.
    shortcut: one retry, raise the stamp count when failures need more attempts.
    The child output is discarded. The daily timer and an explicit repair ignore
    the stamp. Unit-test processes do not spawn unless ``CHAOS_ENGINE_STORE_REFRESH=1``.
    """
    if local_model_generating():
        return "deferred"
    if not _spawn_enabled():
        return "skipped"
    override_palace = os.environ.get("CHAOS_ENGINE_MEMPALACE", "").strip()
    if override_palace:
        try:
            primary_root = resolve_primary_root(cwd).resolve()
            resolved_override = Path(override_palace).expanduser().resolve()
            if not resolved_override.is_relative_to(primary_root):
                return "skipped"
        except (OSError, RuntimeError, ValueError):
            return "skipped"
    try:
        if _spawn_stores_current(cwd):
            return "fresh"
        requested = default_branch_commit(cwd)
        common = resolve_common_dir(cwd)
    except (OSError, RuntimeError):
        return "skipped"
    if common is None:
        return "skipped"
    stamp = common / "chaos-engine" / ATTEMPT_STAMP
    try:
        text = stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else ""
        if _spawn_blocked(text, requested):
            return "cooldown"
        if _refresh_already_running(common):
            return "running"
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(_next_attempt_label(text, requested), encoding="utf-8")
    except OSError:
        return "skipped"
    tool = Path(__file__).resolve().parents[1] / "tool.py"
    primary_root = resolve_primary_root(cwd)
    log_fh = _open_refresh_log(primary_root)
    try:
        popen(  # nosec B603 - owned tool.py argv, no shell.
            refresh_priority_argv([sys.executable, str(tool), "stores", "refresh", "--if-stale"]),
            cwd=str(primary_root),
            **refresh_spawn_kwargs(log_file=log_fh),
        )
    finally:
        if log_fh is not None:
            log_fh.close()
    return "spawned"
def _schedule_tool(project: Path) -> Path:
    tool = project / ".chaos-engine" / "tool.py"
    if tool.is_file():
        return tool
    return project / "chaos-engine" / "tool.py"
def _registry_refresh_command() -> str:
    """One timer walks the store registry. It is not pinned to one project (#115 F4)."""
    registry = _registry_dir()
    from runtime.user_paths import data_dir
    user_tool = str(data_dir() / "current" / "tool.py")
    script = (
        "import json,subprocess,sys\n"
        "from pathlib import Path\n"
        "root=Path(sys.argv[1])\n"
        "user_tool=Path(sys.argv[2])\n"
        "seen=[]\n"
        "paths=sorted(root.glob('*.json')) if root.is_dir() else []\n"
        "for path in paths:\n"
        "    if path.name.endswith('-receipt.json'):\n"
        "        continue\n"
        "    try:\n"
        "        document=json.loads(path.read_text(encoding='utf-8'))\n"
        "    except (OSError, ValueError):\n"
        "        continue\n"
        "    for item in document.get('roots') or []:\n"
        "        if isinstance(item, str) and item not in seen:\n"
        "            seen.append(item)\n"
        "for item in seen:\n"
        "    tool=Path(item)/'.chaos-engine'/'tool.py'\n"
        "    if tool.is_file():\n"
        "        subprocess.call([sys.executable, str(tool), 'stores', 'refresh', '--if-stale'])\n"
        "    elif user_tool.is_file():\n"
        "        subprocess.call([sys.executable, str(user_tool), 'stores', 'refresh', '--if-stale', '--project', item])\n"
    )
    return f"{sys.executable} -c {json.dumps(script)} {registry} {json.dumps(user_tool)}"
def _xml_text(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
def launchd_program(argv: list[str]) -> str:
    """One plist ``<string>`` per argument. Spaces stay inside the element."""
    return "\n".join(f"<string>{_xml_text(part)}</string>" for part in argv)
def _quote_os_arg(part: str) -> str:
    if part == "" or any(character in part for character in ' \t"'):
        return '"' + part.replace('"', '\\"') + '"'
    return part
def systemd_unit(argv: list[str]) -> str:
    """One unit description. Paths with spaces are quoted. Phrase kept for the timer."""
    command = " ".join(_quote_os_arg(part) for part in argv)
    return (
        "[Unit]\n"
        "Description=ChaosEngine stores refresh --if-stale\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        "Nice=19\n"
        "CPUQuota=200%\n"
        "IOSchedulingClass=idle\n"
        "IOWeight=10\n"
        f"ExecStart={command}\n"
    )
def timer_path_doctor(unit_text: str) -> str:
    """Fail when ExecStart names a path that is not on disk. Empty means ok."""
    import shlex
    for raw in unit_text.splitlines():
        line = raw.strip()
        if not line.startswith("ExecStart="):
            continue
        try:
            tokens = shlex.split(line.split("=", 1)[1], posix=os.name != "nt")
        except ValueError:
            return "timer ExecStart is not parseable"
        for token in tokens:
            if token.startswith("-"):
                continue
            if "/" not in token and not token.endswith(".py"):
                continue
            if not Path(token).exists():
                return f"timer ExecStart missing path: {token}"
    return ""
def windows_refresh_cmd(argv: list[str]) -> str:
    quoted = " ".join(
        '"' + part.replace('"', '""') + '"' if (" " in part or "\\" in part) else part
        for part in argv
    )
    return "@echo off\r\nREM stores refresh --if-stale\r\n" + quoted + "\r\n"
def windows_schedule_destination(root: Path) -> Path:
    return Path(root) / "stores-refresh.cmd"
def _schedule_argv() -> list[str]:
    tool = Path(__file__).resolve().parents[1] / "tool.py"
    return [sys.executable, str(tool), "stores", "refresh-registered"]
def install_schedule(project: Path, *, home: Path | None = None) -> Path:
    """Write the user-level daily refresh timer. Does not start it."""
    root = (home or _user_home()).resolve()
    project = project.resolve()
    del project
    argv = _schedule_argv()
    if sys.platform == "darwin":
        destination = root / "Library/LaunchAgents/com.chaosengine.stores.refresh.plist"
        text = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0"><dict>\n'
            "<key>Label</key><string>com.chaosengine.stores.refresh</string>\n"
            "<key>ProgramArguments</key><array>\n"
            f"{launchd_program(argv)}\n"
            "</array>\n"
            "<key>StartCalendarInterval</key><dict><key>Hour</key><integer>3</integer>"
            "<key>Minute</key><integer>15</integer></dict>\n"
            "</dict></plist>\n"
        )
    elif os.name == "nt":
        if home is None:
            from runtime.user_paths import data_dir
            destination = windows_schedule_destination(data_dir())
        else:
            destination = root / "AppData/Local/ChaosEngine/stores-refresh.cmd"
        text = windows_refresh_cmd(argv)
    else:
        destination = root / ".config/systemd/user/chaosengine-stores.timer"
        service = destination.with_name("chaosengine-stores.service")
        service.parent.mkdir(parents=True, exist_ok=True)
        service.write_text(systemd_unit(argv), encoding="utf-8")
        text = (
            "[Unit]\n"
            "Description=Daily ChaosEngine store refresh\n"
            "\n"
            "[Timer]\n"
            "OnCalendar=daily\n"
            "Persistent=true\n"
            "\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8")
    return destination
def _schedule_timer_paths(home: Path | None = None) -> tuple[Path, ...]:
    root = (home or _user_home()).resolve()
    win_paths: list[Path] = []
    if os.name == "nt" and home is None:
        from runtime.user_paths import data_dir
        win_paths.append(windows_schedule_destination(data_dir()))
    win_paths.extend((
        root / "AppData/Local/chaos-engine/stores-refresh.cmd",
        root / "AppData/Local/ChaosEngine/stores-refresh.cmd",
    ))
    return (
        root / ".config/systemd/user/chaosengine-stores.timer",
        root / ".config/systemd/user/chaosengine-stores.service",
        root / "Library/LaunchAgents/com.chaosengine.stores.refresh.plist",
        *dict.fromkeys(win_paths),
    )
def schedule_installed(home: Path | None = None) -> bool:
    """Return whether a user-level timer file is present. Does not query the OS."""
    return any(path.is_file() for path in _schedule_timer_paths(home) if not path.name.endswith(".service"))
def prune_registered_root(project: Path) -> bool:
    """Remove *project* from ``store-registry`` records and return True if other installed roots remain (#807)."""
    target_str = str(Path(project).resolve())
    other_active = False
    try:
        reg_dir = _registry_dir()
    except (OSError, RuntimeError):
        return False
    if not reg_dir.is_dir():
        return False
    for rec_path in sorted(reg_dir.glob("*.json")):
        if rec_path.name.endswith("-receipt.json"):
            continue
        try:
            doc = json.loads(rec_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(doc, dict):
            continue
        roots = [r for r in doc.get("roots", []) if isinstance(r, str) and r]
        kept: list[str] = []
        changed = False
        for item in roots:
            try:
                resolved = str(Path(item).resolve())
            except OSError:
                resolved = item
            if resolved == target_str:
                changed = True
                continue
            if (Path(item) / ".chaos-engine" / "tool.py").is_file():
                other_active = True
                kept.append(item)
            else:
                changed = True
        if changed:
            doc["roots"] = kept
            try:
                rec_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            except OSError:
                pass
    return other_active
def uninstall_schedule(
    project: Path | None = None,
    *,
    home: Path | None = None,
    force: bool = False,
    runner=subprocess.run,
) -> list[Path]:
    """Remove per-user daily store-refresh timer files when no other installed project shares them (#807)."""
    other_active = prune_registered_root(project) if project is not None else False
    if other_active and not force:
        return []
    removed: list[Path] = []
    for path in _schedule_timer_paths(home):
        if path.is_file() or path.is_symlink():
            try:
                path.unlink()
                removed.append(path)
            except OSError:
                continue
    if removed and home is None:
        if sys.platform == "darwin":
            uid = os.getuid() if hasattr(os, "getuid") else 0
            try:
                runner(
                    ["launchctl", "bootout", f"gui/{uid}/com.chaosengine.stores.refresh"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                pass
        elif os.name != "nt":
            try:
                runner(
                    ["systemctl", "--user", "disable", "--now", "chaosengine-stores.timer"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                pass
    return removed
DEFAULT_STALL_SECONDS = 120
STALL_ENV = "CHAOS_ENGINE_STALL_SECONDS"
_POLL_SECONDS = 0.5
def stall_seconds() -> int:
    """Seconds without progress before a store command counts as stalled (#6377)."""
    raw = os.environ.get(STALL_ENV, "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else DEFAULT_STALL_SECONDS
def _descendant_cpu_ticks(pid: int) -> int | None:
    """CPU ticks of a process tree from /proc; None where /proc is unavailable."""
    proc = Path("/proc")
    if not (proc / str(pid) / "stat").is_file():
        return None
    parents: dict[int, list[int]] = {}
    ticks: dict[int, int] = {}
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text(encoding="ascii").rsplit(")", 1)[1].split()
        except (OSError, IndexError, UnicodeDecodeError):
            continue
        child = int(entry.name)
        parents.setdefault(int(fields[1]), []).append(child)
        ticks[child] = int(fields[11]) + int(fields[12])
    return _tree_total(pid, parents, ticks)
def _tree_total(pid: int, parents: dict[int, list[int]], ticks: dict[int, int]) -> int:
    total, pending = 0, [pid]
    while pending:
        current = pending.pop()
        total += ticks.get(current, 0)
        pending.extend(parents.get(current, ()))
    return total
def _psutil_cpu_ticks(pid: int) -> int | None:
    """CPU ticks of a process tree via psutil; None when psutil is missing or fails."""
    try:
        import psutil  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        root = psutil.Process(pid)
        processes = (root, *root.children(recursive=True))
    except psutil.Error:
        return None
    total = 0.0
    for proc in processes:
        try:
            times = proc.cpu_times()
        except psutil.Error:
            continue
        total += times.user + times.system
    return int(total * 100)
def _clock_ticks(clock: str) -> int | None:
    """``[[dd-]hh:]mm:ss`` from ``ps`` as 1/100 s ticks; None when unparsable."""
    seconds = 0.0
    try:
        for part in clock.replace("-", ":").split(":"):
            seconds = seconds * 60 + float(part)
    except ValueError:
        return None
    return int(seconds * 100)
def _ps_cpu_ticks(pid: int) -> int | None:
    """CPU ticks of a process tree via POSIX ``ps`` (macOS/BSD); None when unavailable."""
    ps = shutil.which("ps")
    if not ps or os.name == "nt":
        return None
    try:
        listing = subprocess.run(  # nosec B603 - resolved ps, fixed argv, no shell.
            [ps, "-A", "-o", "pid=,ppid=,time="],
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=5,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    parents: dict[int, list[int]] = {}
    ticks: dict[int, int] = {}
    for fields in (line.split() for line in listing.splitlines()):
        if len(fields) != 3 or not (fields[0].isdigit() and fields[1].isdigit()):
            continue
        value = _clock_ticks(fields[2])
        if value is not None:
            parents.setdefault(int(fields[1]), []).append(int(fields[0]))
            ticks[int(fields[0])] = value
    return _tree_total(pid, parents, ticks) if pid in ticks else None
def windows_spawn_flags() -> int:
    """DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW."""
    return 0x00000008 | 0x00000200 | 0x08000000
def windows_stop_command(pid: int) -> list[str]:
    return ["taskkill", "/F", "/T", "/PID", str(pid)]
def refresh_spawn_kwargs(*, log_file: object | None = None) -> dict[str, object]:
    """Detached refresh. Windows uses creation flags; POSIX keeps a new session."""
    err_sink = subprocess.DEVNULL if log_file is None else log_file
    shared = {"stdout": subprocess.DEVNULL, "stderr": err_sink, "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        return {**shared, "creationflags": windows_spawn_flags()}
    return {**shared, "start_new_session": True}
def _windows_cpu_ticks(pid: int) -> int | None:
    """Process CPU via GetProcessTimes. None off Windows or when the call fails."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return None
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return None
        created, exited = wintypes.FILETIME(), wintypes.FILETIME()
        kernel_time, user_time = wintypes.FILETIME(), wintypes.FILETIME()
        ok = kernel.GetProcessTimes(
            handle,
            ctypes.byref(created),
            ctypes.byref(exited),
            ctypes.byref(kernel_time),
            ctypes.byref(user_time),
        )
        kernel.CloseHandle(handle)
        if not ok:
            return None
        def _hundred_ns(stamp: object) -> int:
            return (int(stamp.dwHighDateTime) << 32) | int(stamp.dwLowDateTime)
        return int((_hundred_ns(user_time) + _hundred_ns(kernel_time)) / 100_000)
    except (AttributeError, OSError, ValueError):
        return None
def stop_process_tree(process: subprocess.Popen) -> None:
    """Kill the child and its children. POSIX uses killpg; Windows uses taskkill /T."""
    if os.name == "nt":
        try:
            subprocess.run(  # nosec B603 - fixed taskkill argv, no shell.
                windows_stop_command(process.pid),
                check=False,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
            except OSError:
                pass
        return
    try:
        import signal
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            process.kill()
        except OSError:
            return
def process_tree_cpu(pid: int) -> int | None:
    """CPU ticks of a process tree: /proc, psutil, Windows, then ``ps``."""
    for probe in (_descendant_cpu_ticks, _psutil_cpu_ticks, _windows_cpu_ticks, _ps_cpu_ticks):
        ticks = probe(pid)
        if ticks is not None:
            return ticks
    return None
OUTPUT_ONLY_STALL_FACTOR = 5
def _storage_progress_signal(paths: tuple[Path | str, ...] | list[Path | str] | None) -> tuple[tuple[str, int, int], ...]:
    if not paths:
        return ()
    snap: list[tuple[str, int, int]] = []
    for raw in paths:
        p = Path(raw)
        try:
            st = p.stat()
        except OSError:
            continue
        snap.append((str(p), st.st_size, st.st_mtime_ns))
        if p.is_dir():
            try:
                children = sorted(p.iterdir())[:32]
            except OSError:
                continue
            for c in children:
                try:
                    cst = c.stat()
                    snap.append((str(c), cst.st_size, cst.st_mtime_ns))
                except OSError:
                    continue
    return tuple(sorted(snap))
def _terminate_stalled_process(proc: subprocess.Popen, args: list[str], limit_s: float) -> None:
    """Stop a stalled/over-budget process tree cleanly without uncontextualized wait timeouts."""
    stop_process_tree(proc)
    try:
        proc.wait(timeout=10)
    except TypeError:
        proc.wait()
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except (subprocess.TimeoutExpired, TypeError, OSError):
            pass
    raise subprocess.TimeoutExpired(args, limit_s)
def run_until_stalled(args: list[str], *, stall_seconds: float | None = None, progress_paths: list[Path | str] | tuple[Path | str, ...] | None = None, max_wall_clock_seconds: float | None = None, extend_wall_on_progress: bool = False, **kwargs: Any) -> subprocess.CompletedProcess:
    """Drop-in for subprocess.run tracking stdout, stderr, CPU ticks, and store/WAL growth (#697)."""
    kwargs.pop("timeout", None)
    wall = kwargs.pop("wall_clock_seconds", None)
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    if os.name != "nt" and "start_new_session" not in kwargs and "creationflags" not in kwargs:
        kwargs["start_new_session"] = True
    env = dict(kwargs.get("env") if kwargs.get("env") is not None else os.environ)
    env.setdefault("PYTHONUNBUFFERED", "1")
    kwargs["env"] = env
    check = kwargs.pop("check", False)
    text = bool(kwargs.pop("text", False) or kwargs.pop("universal_newlines", False))
    capture = kwargs.pop("capture_output", False)
    win = float(stall_seconds or globals()["stall_seconds"]())
    watched = tuple(progress_paths) if progress_paths else ()
    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        if capture:
            kwargs["stdout"], kwargs["stderr"] = out_f, err_f
        proc = subprocess.Popen(args, **kwargs)  # nosec B603
        started = time.monotonic()
        last_mark, last_prog = None, started
        while proc.poll() is None:
            now = time.monotonic()
            for active, limit_s, ref in ((max_wall_clock_seconds is not None and float(max_wall_clock_seconds) > 0, float(max_wall_clock_seconds or 0), started), (wall is not None and float(wall) > 0 and not extend_wall_on_progress, float(wall or 0), started)):
                if active and now - ref >= limit_s:
                    _terminate_stalled_process(proc, args, limit_s)
            time.sleep(_POLL_SECONDS)
            now = time.monotonic()
            cpu, s_sig = process_tree_cpu(proc.pid), _storage_progress_signal(watched)
            mark = (os.fstat(out_f.fileno()).st_size, os.fstat(err_f.fileno()).st_size, cpu, s_sig)
            limit = win if (cpu is not None or bool(s_sig)) else win * OUTPUT_ONLY_STALL_FACTOR
            if mark != last_mark:
                last_mark, last_prog = mark, now
            elif now - last_prog >= limit or (wall is not None and float(wall) > 0 and extend_wall_on_progress and now - last_prog >= float(wall)):
                _terminate_stalled_process(proc, args, win if now - last_prog >= limit else float(wall))
        out_f.seek(0)
        err_f.seek(0)
        stdout, stderr = (out_f.read(), err_f.read()) if capture else (None, None)
    if text and capture:
        stdout, stderr = stdout.decode("utf-8", errors="replace"), stderr.decode("utf-8", errors="replace")
    completed = subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)
    if check:
        completed.check_returncode()
    return completed
def _project_relative(path: str, root: str) -> str:
    """Repository-relative POSIX path. Drive letters compare case-insensitively."""
    text = str(path or "").replace("\\", "/")
    base = str(root or "").replace("\\", "/").rstrip("/")
    if len(text) >= 2 and text[1] == ":":
        text = text[0].casefold() + text[1:]
    if len(base) >= 2 and base[1] == ":":
        base = base[0].casefold() + base[1:]
    prefix = base + "/"
    if text.casefold().startswith(prefix.casefold()):
        return text[len(prefix):]
    return text
def _prune_palace_drawers(cwd: Path) -> None:
    """Drop deleted drawers with the SQLite prune, not a second full mine."""
    import importlib.util
    path = Path(__file__).resolve().with_name("dependencies.py")
    module = _ce_load_module("chaos_engine_dependencies_prune", path)
    try:
        module.prune_mempalace_drawers(cwd)
    except (OSError, RuntimeError, sqlite3.Error):
        return
def prune_stores(
    cwd: Path,
    *,
    apply: bool = False,
    dedup: bool = False,
    max_bytes: int | None = None,
) -> dict[str, object]:
    """Run opt-in MemPalace SQLite dedup, retention, and incremental/VACUUM INTO compaction (#1244)."""
    if apply:
        _prune_palace_drawers(cwd)
    palace = resolve_palace(cwd)
    sp = _ce_load_module("chaos_engine_state_prune_stores", Path(__file__).resolve().with_name("state_prune.py"))
    return sp.prune_mempalace_sqlite(palace / "sqlite_exact.sqlite3", apply=apply, dedup=dedup, max_bytes=max_bytes)
def ensure_knowledge_graph(palace: Path) -> Path:
    """Project-local knowledge graph beside the palace drawers database."""
    return _init_knowledge_graph_db(palace)
def store_coverage(cwd: Path) -> dict[str, object]:
    """Where the shared stores and the knowledge graph live for this checkout."""
    palace = resolve_palace(cwd)
    graph = resolve_graph_out(cwd)
    return {
        "mempalace": str(palace),
        "graphify": str(graph),
        "knowledgeGraph": str(palace / "knowledge_graph.sqlite3"),
        "drawers": palace_drawer_count(palace),
    }
def _registered_refresh_roots() -> list[Path]:
    root = _registry_dir()
    found: list[Path] = []
    if not root.is_dir():
        return found
    for path in sorted(root.glob("*.json")):
        if path.name.endswith("-receipt.json"):
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for item in document.get("roots") or []:
            if isinstance(item, str) and item:
                found.append(Path(item))
    return found
def refresh_registered() -> int:
    """Refresh every registry root. The daily timer calls this once."""
    for root in _registered_refresh_roots():
        try:
            refresh(root, if_stale=True)
        except (OSError, RuntimeError):
            continue
    return 0
PALACE_SOURCE_SIDECAR = "mempalace-source-revision.json"
PALACE_DOCS_SIDECAR = "mempalace-documentation-pages.json"
HOST_EXCLUDE_PREFIXES = (
    ".agents/",
    ".claude/",
    ".codex/",
    ".cursor/",
    ".gemini/",
    ".github/hooks/",
    ".grok/",
    ".opencode/",
    "plugins/",
)
def python_cli() -> str:
    """Interpreter token for repair text. Windows has no python3.exe on PATH."""
    return "py -3" if os.name == "nt" else "python3"
def sqlite_ro_uri(database: Path) -> str:
    """Read-only SQLite URI. file: plus mode=ro, valid on Windows and POSIX."""
    return f"{Path(database).resolve().as_uri()}?mode=ro"
