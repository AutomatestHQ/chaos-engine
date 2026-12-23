from __future__ import annotations
def _dict_lookup(
    node: ast.AST,
    os_mods: set[str],
    shutil_mods: set[str],
    dict_aliases: dict[str, str],
    getattr_names: set[str],
    builtin_mods: set[str],
    vars_names: set[str] | None = None,
) -> tuple[str, ast.AST | None] | None:
    """``mod.__dict__[key]``, ``vars(mod)[key]``, or ``.get`` / ``.pop`` / ``.setdefault`` / ``.__getitem__``."""
    if isinstance(node, ast.Subscript):
        direct = _module_dict_subscript(node, os_mods, shutil_mods)
        if direct is not None:
            return direct
        kind = _dict_object_kind(
            node.value, os_mods, shutil_mods, dict_aliases, getattr_names, builtin_mods, vars_names
        )
        if kind is None:
            return None
        return kind, node.slice
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    if node.func.attr not in _DICT_LOOKUP_ATTRS:
        return None
    kind = _dict_object_kind(
        node.func.value, os_mods, shutil_mods, dict_aliases, getattr_names, builtin_mods, vars_names
    )
    if kind is None:
        return None
    return kind, _dict_key_arg(node)
def _dict_key_class(key: ast.AST | None) -> str:
    """``delete``, ``safe``, or ``unsure`` for a folded dict key."""
    if key is None:
        return "unsure"
    folded = _fold_const_str(key)
    if folded is None:
        return "unsure"
    if folded in _OS_DELETE_FUNCS or folded in _INDIRECT_PY_DELETES:
        return "delete"
    return "safe"
def _assign_names(targets: list[ast.AST]) -> list[str]:
    names: list[str] = []
    for target in targets:
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            names.extend(_assign_names(list(target.elts)))
    return names
def _bind_python_aliases(
    targets: list[ast.AST],
    value: ast.AST,
    os_mods: set[str],
    shutil_mods: set[str],
    dict_aliases: dict[str, str],
    func_aliases: dict[str, tuple[str, str]],
    getattr_names: set[str],
    builtin_mods: set[str],
    vars_names: set[str] | None = None,
) -> None:
    """Remember module aliases, ``d = os.__dict__``, and ``fn = os.__dict__['remove']``."""
    names = _assign_names(targets)
    if not names:
        return
    if isinstance(value, ast.Name):
        if value.id in os_mods:
            os_mods.update(names)
        elif value.id in shutil_mods:
            shutil_mods.update(names)
    lookup = _dict_lookup(
        value, os_mods, shutil_mods, dict_aliases, getattr_names, builtin_mods, vars_names
    )
    kind = (
        None
        if lookup is not None
        else _dict_object_kind(
            value, os_mods, shutil_mods, dict_aliases, getattr_names, builtin_mods, vars_names
        )
    )
    for name in names:
        dict_aliases.pop(name, None)
        func_aliases.pop(name, None)
        if lookup is not None:
            found, key = lookup
            func_aliases[name] = (found, _dict_key_class(key))
        elif kind is not None:
            dict_aliases[name] = kind
def _module_dict_delete_label(
    node: ast.Call,
    os_mods: set[str],
    shutil_mods: set[str],
    dict_aliases: dict[str, str] | None = None,
    getattr_names: set[str] | None = None,
    builtin_mods: set[str] | None = None,
    vars_names: set[str] | None = None,
) -> str | None:
    """``os.__dict__['remove']()``, ``vars``, ``getattr(..., '__dict__')``, and ``.get``.
    Folded keys count, including ``key=``. A non-literal key is refused.
    ``getcwd`` is not a delete. The same rule covers ``shutil`` and aliases,
    including a bound ``vars`` name.
    """
    found = _dict_lookup(
        node.func,
        os_mods,
        shutil_mods,
        dict_aliases or {},
        getattr_names if getattr_names is not None else {"getattr"},
        builtin_mods if builtin_mods is not None else {"builtins", "__builtins__"},
        vars_names if vars_names is not None else {"vars"},
    )
    if found is None:
        return None
    kind, key = found
    if _dict_key_class(key) == "safe":
        return None
    return kind
def _safe_temp_cleanup_ids(
    tree: ast.AST,
    tf_mods: set[str],
    mk_names: set[str],
    ntf_names: set[str],
    path_ctors: set[str],
    pathlib_mods: set[str],
    os_mods: set[str],
    unlink_funcs: set[str],
) -> set[int]:
    """Return AST call ids for provably safe same-scope temp-file cleanup unlinks."""
    safe_ids: set[int] = set()
    cleanup_excs = frozenset({"FileNotFoundError", "OSError"})
    scope_nodes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
    def _is_one_arg(node: ast.AST) -> bool:
        return isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords
    def _has_bool_kw(node: ast.Call, key: str, value: bool) -> bool:
        return any(
            kw.arg == key and isinstance(kw.value, ast.Constant) and kw.value.value is value
            for kw in node.keywords
        )
    def _all_parts_slash_free(node: ast.AST) -> bool:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return "/" not in node.value and "\\" not in node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return _all_parts_slash_free(node.left) and _all_parts_slash_free(node.right)
        if isinstance(node, ast.JoinedStr) and node.values:
            return all(_all_parts_slash_free(part) for part in node.values)
        return False
    def _is_tmp_arg(node: ast.AST) -> bool:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value.endswith(".tmp") and "/" not in node.value and "\\" not in node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return _all_parts_slash_free(node.left) and _is_tmp_arg(node.right)
        if isinstance(node, ast.JoinedStr) and node.values:
            return _all_parts_slash_free(node) and _is_tmp_arg(node.values[-1])
        return False
    def _is_temp_factory(node: ast.AST, direct_names: set[str], attr: str, require_delete_false: bool = False) -> bool:
        if not isinstance(node, ast.Call):
            return False
        func = node.func
        matched = (isinstance(func, ast.Name) and func.id in direct_names) or (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in tf_mods
            and func.attr == attr
        )
        return matched and (not require_delete_false or _has_bool_kw(node, "delete", False))
    bound_factories = mk_names | ntf_names | tf_mods
    def _drop_factory(fname: str) -> None:
        mk_names.discard(fname)
        ntf_names.discard(fname)
        tf_mods.discard(fname)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in bound_factories and isinstance(node.ctx, (ast.Store, ast.Del)):
            _drop_factory(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in tf_mods and isinstance(node.ctx, (ast.Store, ast.Del)):
            _drop_factory(node.value.id)
        elif isinstance(node, ast.arg) and node.arg in bound_factories:
            _drop_factory(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in bound_factories:
            _drop_factory(node.name)
        elif isinstance(node, ast.ExceptHandler) and node.name in bound_factories:
            _drop_factory(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name in bound_factories:
            _drop_factory(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest in bound_factories:
            _drop_factory(node.rest)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                is_canonical = (
                    isinstance(node, ast.Import) and alias.name == "tempfile"
                ) or (
                    isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "tempfile" and alias.name in {"mkstemp", "NamedTemporaryFile"}
                )
                if not is_canonical and bound in bound_factories:
                    _drop_factory(bound)
    def _scan_scope(scope: ast.AST, parent_disqualified: set[str] | None = None) -> set[str]:
        stores: dict[str, int] = {}
        disqualified: set[str] = set()
        propagated: set[str] = set()
        tmp_candidates: set[str] = set()
        ntf_candidates: set[str] = set()
        aliases: list[tuple[str, ast.AST]] = []
        body = (scope.body,) if isinstance(scope, ast.Lambda) else getattr(scope, "body", ())
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = scope.args
            disqualified.update(
                arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg) if arg
            )
        def _note_assign(name: str, value: ast.AST) -> None:
            if _is_temp_factory(value, ntf_names, "NamedTemporaryFile", require_delete_false=True):
                ntf_candidates.add(name)
            elif (
                _is_one_arg(value)
                and isinstance(value.func, ast.Attribute)
                and value.func.attr in {"with_suffix", "with_name"}
                and _is_tmp_arg(value.args[0])
            ):
                tmp_candidates.add(name)
            else:
                aliases.append((name, value))
        stack = list(body)
        while stack:
            node = stack.pop()
            if isinstance(node, scope_nodes):
                if hasattr(node, "name"):
                    disqualified.add(node.name)
                if isinstance(node, ast.Lambda):
                    child_prop = _scan_scope(node, disqualified)
                    disqualified.update(child_prop)
                    propagated.update(child_prop)
                    stack.extend(node.args.defaults)
                    stack.extend(d for d in node.args.kw_defaults if d is not None)
                else:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        stack.extend(node.decorator_list)
                        stack.extend(node.args.defaults)
                        stack.extend(d for d in node.args.kw_defaults if d is not None)
                    elif isinstance(node, ast.ClassDef):
                        stack.extend(node.decorator_list)
                        stack.extend(node.bases)
                        stack.extend(kw.value for kw in node.keywords)
                    child_prop = _scan_scope(node, disqualified)
                    disqualified.update(child_prop)
                    propagated.update(child_prop)
                continue
            if isinstance(node, ast.Name):
                if isinstance(node.ctx, ast.Store):
                    stores[node.id] = stores.get(node.id, 0) + 1
                elif isinstance(node.ctx, ast.Del):
                    disqualified.add(node.id)
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
                if isinstance(node.value, ast.Name) and node.attr in {"name", "__dict__"}:
                    disqualified.add(node.value.id)
                    propagated.add(node.value.id)
            elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "__dict__" and isinstance(node.value.value, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                disqualified.add(node.value.value.id)
                propagated.add(node.value.value.id)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"setattr", "delattr"}:
                if node.args and isinstance(node.args[0], ast.Name):
                    disqualified.add(node.args[0].id)
                    propagated.add(node.args[0].id)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"__setattr__", "__delattr__"} and isinstance(node.func.value, ast.Name):
                disqualified.add(node.func.value.id)
                propagated.add(node.func.value.id)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                disqualified.update(node.names)
                propagated.update(node.names)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                disqualified.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                disqualified.add(node.name)
            elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
                stores[node.name] = stores.get(node.name, 0) + 1
            elif isinstance(node, ast.MatchMapping) and node.rest:
                stores[node.rest] = stores.get(node.rest, 0) + 1
            elif isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if (
                    isinstance(target, (ast.Tuple, ast.List))
                    and len(target.elts) == 2
                    and isinstance(target.elts[1], ast.Name)
                    and _is_temp_factory(node.value, mk_names, "mkstemp")
                ):
                    tmp_candidates.add(target.elts[1].id)
                elif isinstance(target, ast.Name):
                    _note_assign(target.id, node.value)
            elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
                _note_assign(node.target.id, node.value)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if isinstance(item.optional_vars, ast.Name) and _is_temp_factory(
                        item.context_expr, ntf_names, "NamedTemporaryFile", require_delete_false=True
                    ):
                        ntf_candidates.add(item.optional_vars.id)
            stack.extend(ast.iter_child_nodes(node))
        if parent_disqualified is not None:
            parent_disqualified.update(propagated)
        def _is_single(name: str) -> bool:
            return stores.get(name) == 1 and name not in disqualified
        safe_ntf = {name for name in ntf_candidates if _is_single(name)}
        safe_vars = {name for name in tmp_candidates if _is_single(name)}
        def _is_temp_expr(node: ast.AST) -> bool:
            if isinstance(node, ast.Name):
                return node.id in safe_vars
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                return node.attr == "name" and node.value.id in safe_ntf
            return _is_one_arg(node) and _ast_is_path_ctor(node.func, path_ctors, pathlib_mods) and _is_temp_expr(node.args[0])
        safe_vars.update(name for name, value in aliases if _is_single(name) and _is_temp_expr(value))
        def _walk_cleanup(node: ast.AST, in_cleanup: bool, suppresses_exc: bool) -> None:
            if isinstance(node, scope_nodes):
                return
            if isinstance(node, ast.Try):
                catches = suppresses_exc or any(
                    handler.type is None
                    or (isinstance(handler.type, ast.Name) and handler.type.id in cleanup_excs)
                    or (
                        isinstance(handler.type, ast.Tuple)
                        and any(isinstance(elt, ast.Name) and elt.id in cleanup_excs for elt in handler.type.elts)
                    )
                    for handler in node.handlers
                )
                for block, c_flag, s_flag in (
                    (node.body, in_cleanup, catches),
                    (node.orelse, in_cleanup, suppresses_exc),
                    (node.finalbody, True, suppresses_exc),
                ):
                    for stmt in block:
                        _walk_cleanup(stmt, c_flag, s_flag)
                for handler in node.handlers:
                    if handler.type:
                        _walk_cleanup(handler.type, in_cleanup, suppresses_exc)
                    for stmt in handler.body:
                        _walk_cleanup(stmt, True, suppresses_exc)
                return
            if isinstance(node, ast.Call) and in_cleanup:
                func = node.func
                is_unlink_attr = isinstance(func, ast.Attribute) and func.attr == "unlink"
                if (
                    (isinstance(func, ast.Name) and func.id in unlink_funcs)
                    or (is_unlink_attr and isinstance(func.value, ast.Name) and func.value.id in os_mods)
                ):
                    arg = _call_path_arg(node)
                    if suppresses_exc and arg is not None and _is_temp_expr(arg):
                        safe_ids.add(id(node))
                elif is_unlink_attr and _is_temp_expr(func.value) and (suppresses_exc or _has_bool_kw(node, "missing_ok", True)):
                    safe_ids.add(id(node))
            for child in ast.iter_child_nodes(node):
                _walk_cleanup(child, in_cleanup, suppresses_exc)
        for stmt in body:
            _walk_cleanup(stmt, False, False)
        return propagated
    _scan_scope(tree)
    return safe_ids
def _python_entries(segment: str) -> list[tuple[str, bool]]:
    """Return (path, follow_symlinks) for actual Python delete calls in ``segment`` via AST."""
    try:
        tree = ast.parse(segment)
    except SyntaxError as error:
        if RMTREE.search(segment) or PATHLIB_DELETE.search(segment):
            raise Unsure(f"unparsable Python delete: {error.msg}") from error
        return []
    shutil_mods: set[str] = {"shutil"}
    os_mods: set[str] = {"os"}
    pathlib_mods: set[str] = {"pathlib"}
    tf_mods = {"tempfile"}
    mk_names, ntf_names, unlink_funcs = set(), set(), set()
    path_ctors: set[str] = set(_PATH_CTORS)
    direct_funcs: dict[str, bool] = {}  # local name -> follow_symlinks
    builtin_mods: set[str] = {"builtins", "__builtins__"}
    getattr_names: set[str] = {"getattr"}
    vars_names: set[str] = {"vars"}
    dict_aliases: dict[str, str] = {}
    func_aliases: dict[str, tuple[str, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name
                if alias.name == "shutil":
                    shutil_mods.add(bound)
                elif alias.name == "os":
                    os_mods.add(bound)
                elif alias.name == "pathlib":
                    pathlib_mods.add(bound)
                elif alias.name == "tempfile":
                    tf_mods.add(bound)
                elif alias.name == "builtins":
                    builtin_mods.add(bound)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for alias in node.names:
                bound = alias.asname or alias.name
                if node.level == 0 and mod == "shutil" and alias.name == "rmtree":
                    direct_funcs[bound] = True
                    unlink_funcs.discard(bound)
                elif node.level == 0 and mod == "os" and alias.name in _OS_DELETE_FUNCS:
                    direct_funcs[bound] = False
                    if alias.name == "unlink":
                        unlink_funcs.add(bound)
                    else:
                        unlink_funcs.discard(bound)
                elif node.level == 0 and mod == "tempfile" and alias.name == "mkstemp":
                    mk_names.add(bound)
                elif node.level == 0 and mod == "tempfile" and alias.name == "NamedTemporaryFile":
                    ntf_names.add(bound)
                elif node.level == 0 and mod == "pathlib" and alias.name in _PATH_CTORS:
                    path_ctors.add(bound)
                elif node.level == 0 and mod == "builtins" and alias.name == "getattr":
                    getattr_names.add(bound)
                elif node.level == 0 and mod == "builtins" and alias.name == "vars":
                    vars_names.add(bound)
                else:
                    unlink_funcs.discard(bound)
        elif isinstance(node, ast.Assign):
            if _is_getattr_value(node.value, getattr_names, builtin_mods):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        getattr_names.add(target.id)
            if _is_vars_value(node.value, vars_names, builtin_mods, getattr_names):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        vars_names.add(target.id)
            _bind_python_aliases(
                list(node.targets),
                node.value,
                os_mods,
                shutil_mods,
                dict_aliases,
                func_aliases,
                getattr_names,
                builtin_mods,
                vars_names,
            )
        elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            if _is_vars_value(node.value, vars_names, builtin_mods, getattr_names):
                vars_names.add(node.target.id)
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.value is not None
        ):
            if _is_getattr_value(node.value, getattr_names, builtin_mods):
                getattr_names.add(node.target.id)
            if _is_vars_value(node.value, vars_names, builtin_mods, getattr_names):
                vars_names.add(node.target.id)
            _bind_python_aliases(
                [node.target],
                node.value,
                os_mods,
                shutil_mods,
                dict_aliases,
                func_aliases,
                getattr_names,
                builtin_mods,
                vars_names,
            )
    safe_ids = _safe_temp_cleanup_ids(tree, tf_mods, mk_names, ntf_names, path_ctors, pathlib_mods, os_mods, unlink_funcs)
    entries: list[tuple[str, bool]] = []
    def _rec(arg, follow):
        lit = _ast_literal_path(arg, path_ctors, pathlib_mods) if arg is not None else None
        if lit is None: raise Unsure("non-literal path in a Python delete call")
        entries.append((lit, follow))
    def _inspect(node: ast.AST, bound_vars: set[str]) -> None:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Lambda):
            local = set(bound_vars)
            params = [arg.arg for arg in node.func.args.args]
            for index, arg in enumerate(node.args):
                if index < len(params) and _is_vars_value(arg, bound_vars, builtin_mods, getattr_names):
                    local.add(params[index])
                _inspect(arg, bound_vars)
            for keyword in node.keywords:
                if (
                    keyword.arg
                    and keyword.arg in params
                    and _is_vars_value(keyword.value, bound_vars, builtin_mods, getattr_names)
                ):
                    local.add(keyword.arg)
                _inspect(keyword.value, bound_vars)
            _inspect(node.func.body, local)
            return
        if _ambiguous_vars_lookup(
            node, os_mods, shutil_mods, getattr_names, builtin_mods, bound_vars
        ):
            raise Unsure("indirect Python delete")
        if isinstance(node, ast.Call):
            if _is_indirect_getattr_delete(
                node, os_mods, shutil_mods, pathlib_mods, path_ctors, getattr_names, builtin_mods
            ):
                raise Unsure("indirect Python delete via getattr")
            dict_label = _module_dict_delete_label(
                node, os_mods, shutil_mods, dict_aliases, getattr_names, builtin_mods, bound_vars
            )
            if dict_label is not None:
                raise Unsure(f"indirect Python delete via {dict_label}.__dict__")
            if isinstance(node.func, ast.Name) and node.func.id in func_aliases:
                alias_kind, alias_class = func_aliases[node.func.id]
                if alias_class != "safe":
                    raise Unsure(f"indirect Python delete via {alias_kind}.__dict__")
            func = node.func
            if isinstance(func, ast.Name) and func.id in direct_funcs:
                if id(node) not in safe_ids: _rec(_call_path_arg(node), direct_funcs[func.id])
            elif isinstance(func, ast.Attribute):
                val, attr = func.value, func.attr
                if isinstance(val, ast.Name) and val.id in shutil_mods and attr == "rmtree":
                    arg = _call_path_arg(node)
                    literal = _ast_literal_path(arg, path_ctors, pathlib_mods) if arg is not None else None
                    if literal is None:
                        raise Unsure("non-literal path in a Python delete call")
                    entries.append((literal, True))
                elif isinstance(val, ast.Name) and val.id in os_mods and attr in _OS_DELETE_FUNCS:
                    if id(node) not in safe_ids: _rec(_call_path_arg(node), False)
                elif attr in _PATH_DELETE_METHODS:
                    if id(node) not in safe_ids: _rec(val, attr == "rmtree")
        for child in ast.iter_child_nodes(node):
            _inspect(child, bound_vars)
    _inspect(tree, vars_names)
    return entries
def _operands(arguments: list[str], masks: list[str] | None = None) -> list[tuple[str, str | None]]:
    """Non-option operands after optional ``--``, each with its quote mask."""
    targets: list[tuple[str, str | None]] = []
    options = True
    for item, mask in _zip_masks(arguments, masks):
        if options and item == "--":
            options = False
        elif options and item.startswith("-") and item != "-":
            continue
        else:
            targets.append((item, mask))
    return targets
def _rm_recursive(arguments: list[str]) -> bool:
    for item in arguments:
        if item in {"-r", "-R", "--recursive"}:
            return True
        if item.startswith("-") and not item.startswith("--") and any(flag in item for flag in "rR"):
            return True
    return False
def _mv_operands(
    arguments: list[str], masks: list[str] | None = None
) -> tuple[list[tuple[str, str | None]], tuple[str, str | None]]:
    """Return ``mv`` sources and destination, including GNU target-directory mode."""
    pairs = _zip_masks(arguments, masks)
    target: tuple[str, str | None] | None = None
    operands: list[tuple[str, str | None]] = []
    options = True
    index = 0
    while index < len(pairs):
        item, mask = pairs[index]
        if options and item == "--":
            options = False
        elif options and item in {"-t", "--target-directory"}:
            index += 1
            if index >= len(pairs):
                raise Unsure("mv target-directory without destination")
            target = pairs[index]
        elif options and item.startswith("-t") and item != "-t":
            target = (item[2:], mask[2:] if mask else None)
        elif options and item.startswith("--target-directory="):
            value = item.split("=", 1)[1]
            target = (value, mask[len(item) - len(value):] if mask else None)
        elif options and item.startswith("-") and item != "-":
            pass
        else:
            operands.append((item, mask))
        index += 1
    if target is not None:
        if not operands:
            raise Unsure("mv target-directory without source")
        return operands, target
    if len(operands) < 2:
        raise Unsure("mv without source and destination")
    return operands[:-1], operands[-1]
def _mv_entries(
    arguments: list[str], masks: list[str] | None = None
) -> list[tuple[str, bool, str | None]]:
    """``mv`` sources; trailing slash means move-through-contents (follow)."""
    sources, _dest = _mv_operands(arguments, masks)
    return [(item, item.endswith(("/", os.sep)), mask) for item, mask in sources]
def _rsync_entries(
    arguments: list[str], masks: list[str] | None = None
) -> list[tuple[str, bool, str | None]]:
    """``rsync --delete*`` / ``--remove-source-files`` always follow symlink operands."""
    deleteish = any(RS_DELETE.match(item) or item.startswith("--delete-") for item in arguments)
    remove_sources = "--remove-source-files" in arguments
    if not deleteish and not remove_sources:
        return []
    operands = _operands(arguments, masks)
    if len(operands) < 2:
        raise Unsure("rsync delete without source and destination")
    sources, dest = operands[:-1], operands[-1]
    raw = [dest] if deleteish else []
    if remove_sources:
        raw = list(sources) + raw
    if not raw:
        raise Unsure("rsync delete without resolvable targets")
    return [(item, True, mask) for item, mask in raw]
def _resolve_follow(path: Path) -> Path:
    """Realpath for tree ops that follow links; refuse closed when resolution fails."""
    try:
        if path.is_symlink() or path.exists():
            return path.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise Unsure(f"cannot resolve symlink delete target: {path}") from error
    return path
def _expand_entries(raw: list[tuple], cwd: Path) -> list[tuple[Path, bool]]:
    found: list[tuple[Path, bool]] = []
    for entry in raw:
        item, follow = entry[0], entry[1]
        mask = entry[2] if len(entry) > 2 else None
        for path in _expand(item, cwd, quote_mask=mask):
            found.append((path, follow))
    return found
def _literal_mv_dest(raw: str, mask: str | None, cwd: Path) -> Path | None:
    """A non-computed, non-glob destination path, or None when it is not literal."""
    if not raw or UNSURE.search(raw) or _brace_expansion_is_active(raw, mask):
        return None
    expanded = os.path.expanduser(raw)
    base = expanded if os.path.isabs(expanded) else os.path.join(os.fspath(cwd), expanded)
    if glob.has_magic(base):
        return None
    return Path(os.path.normpath(base))
def _mv_preserves_in_repo(
    sources: list[tuple[str, str | None]], dest_operand: tuple[str, str | None], cwd: Path
) -> bool:
    """True when ``mv`` only renames inside this repo and overwrites nothing.
    A computed or glob destination is refused. A destination outside the repo,
    ``/dev/null``, or an existing file (or an existing ``dst/src.name``) is not
    benign: the caller keeps the source-as-delete rule.
    """
    if not sources:
        return False
    dest_raw, dest_mask = dest_operand
    if _literal_mv_dest(dest_raw, dest_mask, cwd) is None:
        _note_span(["mv", *[item for item, _mask in sources], dest_raw])
        raise Unsure(f"computed mv destination: {dest_raw}")
    dest = _literal_mv_dest(dest_raw, dest_mask, cwd)
    if dest is None:
        return False
    if dest.as_posix() == "/dev/null":
        return False
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if top.returncode != 0 or not top.stdout.strip():
        return False
    repo = Path(top.stdout.strip()).resolve()
    try:
        dest_real = dest.resolve()
    except OSError:
        return False
    if dest_real != repo and repo not in dest_real.parents:
        return False
    if not dest.exists() and not dest.is_symlink():
        return True
    if dest.is_dir() and not dest.is_symlink():
        for src, _mask in sources:
            name = Path(src).name
            if not name or name in {".", ".."}:
                return False
            landing = dest / name
            if landing.exists() or landing.is_symlink():
                return False
        return True
    return False
_MV_TRASH_NAMES = frozenset({"trash", ".trash", "$recycle.bin", "recycle.bin"})
_MV_UNSAFE_LONG_FLAGS = frozenset({
    "--force", "--backup", "--suffix", "--update", "--interactive",
    "--no-target-directory", "--exchange", "--strip-trailing-slashes",
})
def _mv_flags_strict_no_clobber(rest: list[str]) -> bool:
    saw_n = False
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok == "--":
            break
        if tok in {"-t", "--target-directory"}:
            i += 2
            continue
        if tok.startswith("--target-directory=") or tok.startswith("-t"):
            i += 1
            continue
        if tok == "--no-clobber":
            saw_n = True
        elif tok in _MV_UNSAFE_LONG_FLAGS or tok.startswith(("--backup=", "--suffix=", "--update=")):
            return False
        elif tok.startswith("--"):
            if tok != "--verbose":
                return False
        elif tok.startswith("-") and tok != "-":
            for ch in tok[1:]:
                if ch in "fbSuiT":
                    return False
                if ch == "n":
                    saw_n = True
                elif ch != "v":
                    return False
        i += 1
    return saw_n
def _has_symlink_below(anchor: Path, target: Path) -> bool:
    if anchor.is_symlink():
        return True
    try:
        rel = target.relative_to(anchor)
    except ValueError:
        return True
    cur = anchor
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False
def _mv_same_fs_non_overwrite(
    sources: list[tuple[str, str | None]],
    dest_operand: tuple[str, str | None],
    rest: list[str],
    cwd: Path,
) -> bool:
    """Narrow same-FS atomic ``mv -n`` allowance; rejects cross-FS, overwrite flags, traversal, symlinks, trash, and repo escapes."""
    if not sources or not _mv_flags_strict_no_clobber(rest):
        return False
    dest_raw, dest_mask = dest_operand
    if ".." in re.split(r"[/\\]", dest_raw):
        return False
    dest = _literal_mv_dest(dest_raw, dest_mask, cwd)
    if dest is None or dest.as_posix() == "/dev/null" or ".git" in dest.parts or dest.is_symlink():
        return False
    if any(p.casefold() in _MV_TRASH_NAMES or p.casefold().startswith(".trash-") for p in dest.parts):
        return False
    dest_is_dir = dest.is_dir()
    if dest.exists() and not dest_is_dir:
        return False
    dest_parent = dest if dest_is_dir else dest.parent
    if dest_parent.is_symlink() or not dest_parent.is_dir():
        return False
    try:
        dest_parent_st = os.lstat(dest_parent)
        dest_parent_real = Path(os.path.realpath(dest_parent))
        cwd_real = cwd.resolve()
    except OSError:
        return False
    dest_real = dest_parent_real if dest_is_dir else (dest_parent_real / dest.name)
    if never_touch(dest) or never_touch(dest_real):
        return False
    seen_names: set[str] = set()
    for src_raw, src_mask in sources:
        if not src_raw or src_raw.endswith(("/", os.sep)) or ".." in re.split(r"[/\\]", src_raw):
            return False
        src = _literal_mv_dest(src_raw, src_mask, cwd)
        if src is None or ".git" in src.parts or src.is_symlink() or src.name in {"", ".", ".."}:
            return False
        if dest_is_dir:
            landing = dest / src.name
            if src.name in seen_names or landing.exists() or landing.is_symlink() or never_touch(landing):
                return False
            seen_names.add(src.name)
        try:
            src_st, src_parent_st = os.lstat(src), os.lstat(src.parent)
            src_real = Path(os.path.realpath(src))
            common_abs = Path(os.path.commonpath([str(src), str(dest)]))
            common_real = Path(os.path.realpath(common_abs))
        except (OSError, ValueError):
            return False
        if src_st.st_dev != src_parent_st.st_dev or src_st.st_dev != dest_parent_st.st_dev:
            return False
        if os.name == "nt" and src.drive.casefold() != dest.drive.casefold():
            return False
        if len(common_real.parts) < 3 or _has_symlink_below(common_abs, src) or _has_symlink_below(common_abs, dest):
            return False
        if src_real == dest_real or src_real in dest_real.parents or src_real == cwd_real or src_real in cwd_real.parents:
            return False
        if src.is_dir() and ((src / ".git").exists() or (src / ".git").is_symlink()):
            return False
        if never_touch(src) or never_touch(src_real):
            return False
        src_top = _git(src.parent, "rev-parse", "--show-toplevel")
        if src_top.returncode == 0 and src_top.stdout.strip():
            repo = Path(src_top.stdout.strip()).resolve()
            if dest_real != repo and repo not in dest_real.parents:
                return False
    return True
def _segment_targets(
    arguments: list[str],
    cwd: Path,
    *,
    cwd_computed: bool = False,
    quote_masks: list[str] | None = None,
) -> list[tuple[Path, bool]]:
    head, rest = _head(arguments)
    rest_masks = _suffix_masks(arguments, rest, quote_masks)
    if not _is_allowed_runner_ldconfig_head(head, arguments):
        _refuse_computed_head(head, arguments)
    if head in {"rm", "unlink", "shred"}:
        targets = _rm_targets(rest, rest_masks)
        if cwd_computed and _needs_computed_cwd([item for item, _mask in targets]):
            raise Unsure("cd to a computed path before a delete")
        recursive = _rm_recursive(rest)
        return _expand_entries(
            [
                (item, recursive and item.endswith(("/", os.sep)), mask)
                for item, mask in targets
            ],
            cwd,
        )
    if head == "mv":
        entries = _mv_entries(rest, rest_masks)
        if cwd_computed and _needs_computed_cwd([item for item, _follow, _mask in entries]):
            raise Unsure("cd to a computed path before a delete")
        sources, dest = _mv_operands(rest, rest_masks)
        if not cwd_computed and (
            _mv_preserves_in_repo(sources, dest, cwd)
            or _mv_same_fs_non_overwrite(sources, dest, rest, cwd)
        ):
            return []
        if entries:
            _note_span(arguments)
        return _expand_entries(entries, cwd)
    if head == "rsync":
        entries = _rsync_entries(rest, rest_masks)
        if entries and cwd_computed and _needs_computed_cwd([item for item, _follow, _mask in entries]):
            raise Unsure("cd to a computed path before a delete")
        return _expand_entries(entries, cwd)
    if head == "find":
        raw = _find_targets(rest, rest_masks)
        if raw and cwd_computed and _needs_computed_cwd([item for item, _mask in raw]):
            raise Unsure("cd to a computed path before a delete")
        return _expand_entries([(item, True, mask) for item, mask in raw], cwd)
    if head == "git":
        raw = _git_clean_targets(_drop_git_options(rest, rest_masks)) or []
        if raw and cwd_computed and _needs_computed_cwd([item for item, _mask in raw]):
            raise Unsure("cd to a computed path before a delete")
        return _expand_entries([(item, False, mask) for item, mask in raw], cwd)
    if head in {"xargs", "parallel"} and DELETE_WORD.search(" ".join(rest)):
        if cwd_computed:
            raise Unsure("cd to a computed path before a delete")
        raise Unsure("xargs/parallel delete: targets come from stdin")
    if head == "eval":
        script = " ".join(rest)
        if script:
            return _command_targets(script, cwd, cwd_computed=cwd_computed)[0]
        return []
    if head in SHELLS or head in _SCRIPT_DOT_COMMANDS:
        script = _shell_c_script(rest) if head in SHELLS else None
        if script is None and any(_is_process_sub_word(word) for word in rest):
            raise Unsure("shell process substitution")
        if script is not None:
            return _command_targets(script, cwd, cwd_computed=cwd_computed)[0]
    return []
class _Heredoc:
    __slots__ = ("body", "closed", "delimiter", "quoted", "strip_tabs")
    def __init__(self, delimiter: str, strip_tabs: bool, quoted: bool) -> None:
        self.delimiter = delimiter
        self.strip_tabs = strip_tabs
        self.quoted = quoted
        self.body = ""
        self.closed = False
class _SimpleCommand:
    __slots__ = ("cmd_subs", "here_strings", "heredocs", "word_masks", "words")
    def __init__(self) -> None:
        self.words: list[str] = []
        self.word_masks: list[str] = []
        self.heredocs: list[_Heredoc] = []
        self.here_strings: list[str] = []
        self.cmd_subs: list[str] = []
def _scan_single_quote(text: str, pos: int) -> tuple[str, int]:
    """Scan '...' starting at the opening quote; raises ValueError if unclosed."""
    end = text.find("'", pos + 1)
    if end == -1:
        raise ValueError("No closing quotation")
    return text[pos + 1 : end], end + 1
_ANSI_C_SIMPLE = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
}
_ANSI_C_HEX = frozenset("0123456789abcdefABCDEF")
_ANSI_C_OCTAL = frozenset("01234567")
def _decode_ansi_c_escape(text: str, index: int) -> tuple[str, int]:
    """Decode one ANSI-C escape. ``index`` points at the character after the backslash."""
    n = len(text)
    if index >= n:
        raise ValueError("No closing quotation")
    ch = text[index]
    simple = _ANSI_C_SIMPLE.get(ch)
    if simple is not None:
        return simple, index + 1
    if ch == "x":
        end = index + 1
        limit = min(n, index + 3)
        while end < limit and text[end] in _ANSI_C_HEX:
            end += 1
        if end == index + 1:
            return "x", index + 1
        return chr(int(text[index + 1 : end], 16)), end
    if ch in {"u", "U"}:
        width = 4 if ch == "u" else 8
        end = index + 1
        limit = min(n, index + 1 + width)
        while end < limit and text[end] in _ANSI_C_HEX:
            end += 1
        if end == index + 1:
            return ch, index + 1
        code = int(text[index + 1 : end], 16)
        if code > 0x10FFFF:
            return "\ufffd", end
        try:
            return chr(code), end
        except ValueError:
            return "\ufffd", end
    if ch in _ANSI_C_OCTAL:
        end = index + 1
        limit = min(n, index + 3)
        while end < limit and text[end] in _ANSI_C_OCTAL:
            end += 1
        return chr(int(text[index:end], 8) & 0xFF), end
    return ch, index + 1
def _scan_ansi_c_quote(text: str, pos: int) -> tuple[str, int]:
    """Scan $'...' starting at '$'; raises ValueError if unclosed.
    Decodes ``\\xHH`` (1-2 hex), octal ``\\0``..``\\377`` (1-3 digits),
    ``\\uHHHH``, ``\\UHHHHHHHH``, and the standard single-character escapes.
    """
    index = pos + 2
    n = len(text)
    out: list[str] = []
    while index < n:
        ch = text[index]
        if ch == "\\":
            decoded, index = _decode_ansi_c_escape(text, index + 1)
            out.append(decoded)
            continue
        if ch == "'":
            return "".join(out), index + 1
        out.append(ch)
        index += 1
    raise ValueError("No closing quotation")
def _scan_backtick(text: str, pos: int, *, in_dquote: bool) -> tuple[str, int]:
    """Scan `...` starting at opening backtick; returns (inner_cmd, next_pos)."""
    index = pos + 1
    n = len(text)
    out: list[str] = []
    escapable = {"$", "`", "\\"} | ({'"'} if in_dquote else set())
    while index < n:
        ch = text[index]
        if ch == "\\":
            if index + 1 < n and text[index + 1] in escapable:
                out.append(text[index + 1])
                index += 2
            else:
                out.append(ch)
                index += 1
        elif ch == "`":
            return "".join(out), index + 1
        else:
            out.append(ch)
            index += 1
    raise ValueError("No closing quotation")
def _scan_balanced_paren(text: str, pos: int) -> int:
    """Given text[pos] == '(', return index right after matching ')'. Raises ValueError if unclosed."""
    depth = 0
    index = pos
    n = len(text)
    case_stack: list[tuple[int, str]] = []
    cmd_start = True
    after_time = False
    after_coproc = False
    boundary = " \t\r\n;&|()<>#"
    def skip_continuation(at: int) -> int:
        if at < n and text[at] == "\\":
            if at + 1 < n and text[at + 1] == "\n":
                return at + 2
            if at + 2 < n and text[at + 1] == "\r" and text[at + 2] == "\n":
                return at + 3
        return at
    def escaped(at: int) -> bool:
        count = 0
        cursor = at - 1
        while cursor >= 0 and text[cursor] == "\\":
            count += 1
            cursor -= 1
        return count % 2 == 1
    def clear_after() -> None:
        nonlocal after_time, after_coproc
        after_time = False
        after_coproc = False
    def word_end(at: int) -> int | None:
        """End of one word at at, including quotes and backslash escapes.
        An unquoted reserved control word stays for the main scan to handle.
        """
        scan = at
        chars: list[str] = []
        quoted = False
        while scan < n:
            ch = text[scan]
            if ch in boundary:
                break
            if ch == "\\":
                stepped = skip_continuation(scan)
                if stepped != scan:
                    scan = stepped
                    continue
                if scan + 1 < n and text[scan + 1] not in "\n\r":
                    chars.append(text[scan + 1])
                    quoted = True
                    scan += 2
                    continue
                break
            if ch == "'":
                end = scan + 1
                while end < n and text[end] != "'":
                    end += 1
                if end >= n:
                    break
                chars.append(text[scan + 1 : end])
                quoted = True
                scan = end + 1
                continue
            if ch == '"':
                end = scan + 1
                while end < n:
                    if text[end] == '"' and not escaped(end):
                        break
                    end += 1
                if end >= n:
                    break
                chars.append(text[scan + 1 : end])
                quoted = True
                scan = end + 1
                continue
            if text.startswith("$'", scan):
                end = scan + 2
                while end < n and text[end] != "'":
                    end += 2 if text[end] == "\\" and end + 1 < n else 1
                if end >= n:
                    break
                chars.append(text[scan + 2 : end])
                quoted = True
                scan = end + 1
                continue
            chars.append(ch)
            scan += 1
        if not chars and not quoted:
            return None
        if not quoted and "".join(chars) in {
            "case", "if", "while", "until", "for", "select",
        }:
            return None
        after = skip_continuation(scan) if scan < n else scan
        if after < n and text[after] not in boundary:
            return None
        return scan
    def redirection_end(at: int) -> int | None:
        """End of one prefix redirection at at, leaving command state intact."""
        scan = at
        if text[scan].isdigit():
            while scan < n and text[scan].isdigit():
                scan += 1
        if scan >= n or text[scan] not in "<>":
            return None
        for operator in ("<<<", "<<", ">>", "<>", ">&", "<&"):
            if text.startswith(operator, scan):
                scan += len(operator)
                break
        else:
            scan += 1
        while scan < n and text[scan] in " \t":
            scan += 1
        stepped = skip_continuation(scan)
        while stepped != scan:
            scan = stepped
            while scan < n and text[scan] in " \t":
                scan += 1
            stepped = skip_continuation(scan)
        if scan >= n or text[scan] in "\r\n" or text[scan] in boundary:
            return None
        if text[scan] == "&":
            scan += 1
            while scan < n and text[scan].isdigit():
                scan += 1
            return scan
        return word_end(scan) or scan + 1
    while index < n:
        ch = text[index]
        if after_time and cmd_start and ch == "-":
            opt_chars: list[str] = []
            scan = index
            while scan < n:
                if text[scan] in boundary:
                    break
                stepped = skip_continuation(scan)
                if stepped != scan:
                    scan = stepped
                    continue
                opt_chars.append(text[scan])
                scan += 1
            opt = "".join(opt_chars)
            if opt == "-p":
                index = scan
                continue
            if opt == "--":
                after_time = False
                index = scan
                continue
        if after_coproc and cmd_start:
            name_end = word_end(index)
            if name_end is not None:
                index = name_end
                continue
        if cmd_start:
            redir_end = redirection_end(index)
            if redir_end is not None:
                index = redir_end
                continue
        if ch == "\\":
            if index + 2 < n and text[index + 1] == "\r" and text[index + 2] == "\n":
                index += 3
            else:
                index += 2
            continue
        if ch == "'":
            _, index = _scan_single_quote(text, index)
            cmd_start = False
            clear_after()
            continue
        if ch == "$" and index + 1 < n and text[index + 1] == "'":
            _, index = _scan_ansi_c_quote(text, index)
            cmd_start = False
            clear_after()
            continue
        if ch == '"':
            _, index = _scan_double_quote(text, index, None)
            cmd_start = False
            clear_after()
            continue
        if ch == "`":
            _, index = _scan_backtick(text, index, in_dquote=False)
            cmd_start = False
            clear_after()
            continue
        if ch == "#" and (index == pos or text[index - 1] in " \t\n;&|({"):
            nl = text.find("\n", index)
            index = n if nl == -1 else nl + 1
            continue
        if ch == ";":
            end = index + 1
            while end < n and text[end] == ";":
                end += 1
            if end < n and text[end] == "&":
                end += 1
            if (
                end - index >= 2
                and case_stack
                and case_stack[-1][0] == depth
                and case_stack[-1][1] == "body"
            ):
                case_stack[-1] = (depth, "pattern")
            cmd_start = True
            clear_after()
            index = end
            continue
        if ch in "|&\n":
            end = index + 1
            while end < n and text[end] in "|&":
                end += 1
            if not (
                ch == "|"
                and case_stack
                and case_stack[-1] == (depth, "pattern")
            ):
                cmd_start = True
                clear_after()
            index = end
            continue
        if ch == "!" and cmd_start:
            index += 1
            continue
        if ch == "{":
            cmd_start = True
            clear_after()
            index += 1
            continue
        if ch == "}":
            cmd_start = False
            clear_after()
            index += 1
            continue
        if ch.isalpha() or ch == "_":
            word_chars: list[str] = []
            scan = index
            while scan < n:
                if text[scan].isalnum() or text[scan] == "_":
                    word_chars.append(text[scan])
                    scan += 1
                    continue
                stepped = skip_continuation(scan)
                if stepped != scan:
                    scan = stepped
                    continue
                break
            word = "".join(word_chars)
            end = scan
            prev = text[index - 1] if index > pos else " "
            after_end = skip_continuation(end) if end < n else end
            following = text[after_end] if after_end < n else " "
            reserved = (
                prev in " \t\r\n;&|()<>!{"
                and following in boundary
                and word in {
                    "case", "esac", "in", "if", "then", "else", "elif",
                    "while", "until", "do", "time", "coproc",
                }
            )
            if cmd_start:
                if reserved and word == "case":
                    case_stack.append((depth, "in_head"))
                    cmd_start = False
                    clear_after()
                    index = end
                    continue
                if (
                    reserved
                    and word == "esac"
                    and case_stack
                    and case_stack[-1][0] == depth
                    and case_stack[-1][1] in {"pattern", "body"}
                ):
                    case_stack.pop()
                    cmd_start = False
                    clear_after()
                    index = end
                    continue
                if reserved and word == "time":
                    cmd_start = True
                    after_time = True
                    after_coproc = False
                    index = end
                    continue
                if reserved and word == "coproc":
                    cmd_start = True
                    after_coproc = True
                    after_time = False
                    index = end
                    continue
                if not reserved or word not in {
                    "then", "do", "else", "elif", "if", "while", "until", "time", "coproc",
                }:
                    cmd_start = False
                clear_after()
            if (
                reserved
                and word == "in"
                and case_stack
                and case_stack[-1][0] == depth
                and case_stack[-1][1] == "in_head"
            ):
                case_stack[-1] = (depth, "pattern")
            index = end
            continue
        if ch == "(":
            if (
                case_stack
                and case_stack[-1][0] == depth
                and case_stack[-1][1] == "pattern"
            ):
                cmd_start = False
                clear_after()
                index += 1
                continue
            depth += 1
            cmd_start = True
            clear_after()
            index += 1
            continue
        if ch == ")":
            if (
                case_stack
                and case_stack[-1][0] == depth
                and case_stack[-1][1] == "pattern"
            ):
                case_stack[-1] = (depth, "body")
                cmd_start = True
                clear_after()
                index += 1
                continue
            depth -= 1
            cmd_start = False
            clear_after()
            index += 1
            if depth == 0:
                if case_stack:
                    raise ValueError("unparsable case inside command substitution")
                return index
            continue
        if ch in " \t\r":
            index += 1
            continue
        cmd_start = False
        clear_after()
        index += 1
    raise ValueError("Unclosed parenthesis")
def _scan_balanced_brace(text: str, pos: int, cmd_subs: list[str] | None) -> int:
    """Given text[pos:pos+2] == '${', return index right after matching '}'."""
    depth = 0
    index = pos + 1  # at '{'
    n = len(text)
    while index < n:
        ch = text[index]
        if ch == "\\":
            index += 2
            continue
        if ch == "'":
            _, index = _scan_single_quote(text, index)
            continue
        if ch == "$" and index + 1 < n and text[index + 1] == "'":
            _, index = _scan_ansi_c_quote(text, index)
            continue
        if ch == '"':
            _, index = _scan_double_quote(text, index, cmd_subs)
            continue
        if ch == "`":
            inner, index = _scan_backtick(text, index, in_dquote=False)
            if cmd_subs is not None:
                cmd_subs.append(inner)
            continue
        if ch == "$" and index + 1 < n and text[index + 1] == "(":
            end = _scan_balanced_paren(text, index + 1)
            if _is_arithmetic_expansion(text, index, end):
                _note_arith_cmd_subs(text, index, end, cmd_subs)
            elif cmd_subs is not None:
                cmd_subs.append(text[index + 2 : end - 1])
            index = end
            continue
        if ch == "{":
            depth += 1
            index += 1
        elif ch == "}":
            depth -= 1
            index += 1
            if depth == 0:
                return index
        else:
            index += 1
    raise ValueError("Unclosed parameter expansion")
def _scan_double_quote(text: str, pos: int, cmd_subs: list[str] | None) -> tuple[str, int]:
    """Scan \"...\" starting at opening quote; collects $(...) and `...` into cmd_subs."""
    index = pos + 1
    n = len(text)
    out: list[str] = []
    while index < n:
        ch = text[index]
        if ch == "\\":
            if index + 1 < n:
                nxt = text[index + 1]
                if nxt == "\n":
                    index += 2
                    continue
                if nxt in {'"', "\\", "$", "`"}:
                    out.append(nxt)
                    index += 2
                    continue
            out.append(ch)
            index += 1
            continue
        if ch == '"':
            return "".join(out), index + 1
        if ch == "`":
            inner, end = _scan_backtick(text, index, in_dquote=True)
            if cmd_subs is not None:
                cmd_subs.append(inner)
            out.append(text[index:end])
            index = end
            continue
        if ch == "$" and index + 1 < n:
            nxt = text[index + 1]
            if nxt == "(":
                end = _scan_balanced_paren(text, index + 1)
                if _is_arithmetic_expansion(text, index, end):
                    _note_arith_cmd_subs(text, index, end, cmd_subs)
                elif cmd_subs is not None:
                    cmd_subs.append(text[index + 2 : end - 1])
                out.append(text[index:end])
                index = end
                continue
            if nxt == "{":
                end = _scan_balanced_brace(text, index, cmd_subs)
                out.append(text[index:end])
                index = end
                continue
        out.append(ch)
        index += 1
    raise ValueError("No closing quotation")
def _is_arithmetic_expansion(text: str, dollar_at: int, end: int) -> bool:
    """True only for a genuine ``$(( ... ))`` arithmetic expansion.
    The inner ``(`` at ``dollar_at + 2`` must close at the second-to-last
    ``)``. If it closes earlier, the construct is ``$( (cmd); more )`` -- a
    command substitution holding a subshell -- and its whole body is a command.
    """
    if dollar_at + 2 >= len(text) or text[dollar_at + 2] != "(":
        return False
    try:
        return _scan_balanced_paren(text, dollar_at + 2) == end - 1
    except ValueError:
        return False
def _note_arith_cmd_subs(text: str, dollar_at: int, end: int, cmd_subs: list[str] | None) -> None:
    """Collect ``$(...)`` and backticks inside the body of ``$(( ... ))``."""
    if cmd_subs is None:
        return
    body_start = dollar_at + 3
    body_end = end - 2
    if body_end <= body_start:
        return
    cmd_subs.extend(_scan_heredoc_cmd_subs(text[body_start:body_end]))
def _scan_heredoc_cmd_subs(body: str) -> list[str]:
    """Extract unescaped $(...) and `...` substitutions from an unquoted heredoc body.
    Process substitutions are not expanded inside heredocs, so ``<(...)`` and
    ``>(...)`` are data here.
    """
    subs: list[str] = []
    index = 0
    n = len(body)
    while index < n:
        ch = body[index]
        if ch == "\\":
            index += 2
            continue
        if ch == "`":
            try:
                inner, index = _scan_backtick(body, index, in_dquote=False)
                subs.append(inner)
            except ValueError:
                index += 1
            continue
        if ch == "$" and index + 1 < n and body[index + 1] == "(":
            try:
                end = _scan_balanced_paren(body, index + 1)
            except ValueError:
                index += 2
                continue
            if _is_arithmetic_expansion(body, index, end):
                _note_arith_cmd_subs(body, index, end, subs)
            else:
                subs.append(body[index + 2 : end - 1])
            index = end
            continue
        index += 1
    return subs
def _scan_array_cmd_subs(body: str) -> list[str]:
    """Extract command substitutions from an array literal's ``(...)`` body.
    Single quotes, ANSI-C quotes, and comments hide substitutions. Double
    quotes allow ``$(...)``, ``$((...))``, and backticks. Unquoted text also
    allows ``<(...)`` and ``>(...)`` process substitutions.
    """
    subs: list[str] = []
    index = 0
    n = len(body)
    while index < n:
        ch = body[index]
        if ch == "\\":
            index += 2
            continue
        if ch == "#" and (index == 0 or body[index - 1] in " \t\n"):
            nl = body.find("\n", index)
            index = n if nl == -1 else nl + 1
            continue
        if ch == "'":
            try:
                _, index = _scan_single_quote(body, index)
            except ValueError:
                index += 1
            continue
        if ch == "$" and index + 1 < n and body[index + 1] == "'":
            try:
                _, index = _scan_ansi_c_quote(body, index)
            except ValueError:
                index += 2
            continue
        if ch == '"':
            try:
                _, index = _scan_double_quote(body, index, subs)
            except ValueError:
                index += 1
            continue
        if ch == "`":
            try:
                inner, index = _scan_backtick(body, index, in_dquote=False)
                subs.append(inner)
            except ValueError:
                index += 1
            continue
        if ch == "$" and index + 1 < n and body[index + 1] == "(":
            try:
                end = _scan_balanced_paren(body, index + 1)
            except ValueError:
                index += 2
                continue
            if _is_arithmetic_expansion(body, index, end):
                _note_arith_cmd_subs(body, index, end, subs)
            else:
                subs.append(body[index + 2 : end - 1])
            index = end
            continue
        if ch in "<>" and index + 1 < n and body[index + 1] == "(":
            try:
                end = _scan_balanced_paren(body, index + 1)
            except ValueError:
                index += 2
                continue
            subs.append(body[index + 2 : end - 1])
            index = end
            continue
        index += 1
    return subs
def _read_shell_word(
    text: str,
    pos: int,
    cmd_subs: list[str] | None,
) -> tuple[str, int, bool, str]:
    """Read one shell word. Returns (value, next_pos, had_quotes, quote_mask).
    ``quote_mask`` aligns with ``value``. ``1`` means that character was
    single-quoted, double-quoted, ANSI-C quoted, or backslash-escaped.
    """
    n = len(text)
    out: list[str] = []
    mask: list[str] = []
    quoted = False
    index = pos
    def push(chunk: str, quoted_chunk: bool) -> None:
        out.append(chunk)
        mask.append(("1" if quoted_chunk else "0") * len(chunk))
    while index < n:
        ch = text[index]
        if ch in " \t\n;&|()<>":
            if ch in "<>" and index + 1 < n and text[index + 1] == "(":
                end = _scan_balanced_paren(text, index + 1)
                if cmd_subs is not None:
                    cmd_subs.append(text[index + 2 : end - 1])
                push(text[index:end], False)
                index = end
                continue
            if ch == "(" and out and "".join(out).endswith("="):
                end = _scan_balanced_paren(text, index)
                if cmd_subs is not None:
                    cmd_subs.extend(_scan_array_cmd_subs(text[index + 1 : end - 1]))
                push(text[index:end], False)
                index = end
                continue
            break
        if ch == "\\":
            quoted = True
            if index + 1 < n:
                if text[index + 1] == "\n":
                    index += 2
                    continue
                push(text[index + 1], True)
                index += 2
                continue
            index += 1
            continue
        if ch == "'":
            quoted = True
            val, index = _scan_single_quote(text, index)
            push(val, True)
            continue
        if ch == '"':
            quoted = True
            val, index = _scan_double_quote(text, index, cmd_subs)
            push(val, True)
            continue
        if ch == "`":
            inner, end = _scan_backtick(text, index, in_dquote=False)
            if cmd_subs is not None:
                cmd_subs.append(inner)
            push(text[index:end], False)
            index = end
            continue
        if ch == "$" and index + 1 < n:
            nxt = text[index + 1]
            if nxt == "'":
                quoted = True
                val, index = _scan_ansi_c_quote(text, index)
                push(val, True)
                continue
            if nxt == '"':
                quoted = True
                val, index = _scan_double_quote(text, index + 1, cmd_subs)
                push(val, True)
                continue
            if nxt == "(":
                end = _scan_balanced_paren(text, index + 1)
                if _is_arithmetic_expansion(text, index, end):
                    _note_arith_cmd_subs(text, index, end, cmd_subs)
                elif cmd_subs is not None:
                    cmd_subs.append(text[index + 2 : end - 1])
                push(text[index:end], False)
                index = end
                continue
            if nxt == "{":
                end = _scan_balanced_brace(text, index, cmd_subs)
                push(text[index:end], False)
                index = end
                continue
        push(ch, False)
        index += 1
    return "".join(out), index, quoted, "".join(mask)
def _scan_bash_cond(text: str, pos: int, cmd_subs: list[str] | None = None) -> int:
    """Scan bash ``[[ ... ]]`` conditional expression, recording nested command substitutions."""
    n = len(text)
    index = pos + 2
    paren_depth = 0
    while index < n:
        ch = text[index]
        if ch == "\\":
            index += 2 if index + 1 < n else 1
            continue
        if ch == "'":
            _, index = _scan_single_quote(text, index)
            continue
        if ch == '"':
            _, index = _scan_double_quote(text, index, cmd_subs)
            continue
        if ch == "`":
            inner, index = _scan_backtick(text, index, in_dquote=False)
            if cmd_subs is not None:
                cmd_subs.append(inner)
            continue
        if ch == "$" and index + 1 < n:
            nxt = text[index + 1]
            if nxt == "'":
                _, index = _scan_ansi_c_quote(text, index)
                continue
            if nxt == '"':
                _, index = _scan_double_quote(text, index + 1, cmd_subs)
                continue
            if nxt == "(":
                end = _scan_balanced_paren(text, index + 1)
                if _is_arithmetic_expansion(text, index, end):
                    _note_arith_cmd_subs(text, index, end, cmd_subs)
                elif cmd_subs is not None:
                    cmd_subs.append(text[index + 2 : end - 1])
                index = end
                continue
            if nxt == "{":
                index = _scan_balanced_brace(text, index, cmd_subs)
                continue
        if ch == "(":
            paren_depth += 1
            index += 1
            continue
        if ch == ")":
            if paren_depth > 0:
                paren_depth -= 1
            index += 1
            continue
        if (
            paren_depth == 0
            and text.startswith("]]", index)
            and text[index - 1] in " \t\r\n()"
            and (index + 2 == n or text[index + 2] in " \t\r\n;&|)")
        ):
            return index + 2
        index += 1
    raise ValueError("No closing ]]")
def _read_heredoc_delimiter(text: str, pos: int) -> tuple[str, bool, int]:
    """Read a heredoc delimiter word; returns (delimiter, quoted, next_pos)."""
    n = len(text)
    while pos < n and text[pos] in " \t":
        pos += 1
    out: list[str] = []
    quoted = False
    while pos < n and text[pos] not in " \t\n;&|()<>":
        ch = text[pos]
        if ch == "'":
            quoted = True
            end = text.find("'", pos + 1)
            if end == -1 or "\n" in text[pos + 1 : end]:
                raise ValueError("No closing quotation")
            out.append(text[pos + 1 : end])
            pos = end + 1
        elif ch == '"':
            quoted = True
            pos += 1
            closed = False
            while pos < n and text[pos] != "\n":
                if text[pos] == "\\" and pos + 1 < n and text[pos + 1] in {'"', "\\"}:
                    out.append(text[pos + 1])
                    pos += 2
                elif text[pos] == '"':
                    pos += 1
                    closed = True
                    break
                else:
                    out.append(text[pos])
                    pos += 1
            if not closed:
                raise ValueError("No closing quotation")
        elif ch == "$" and pos + 1 < n and text[pos + 1] == "'":
            quoted = True
            val, pos = _scan_ansi_c_quote(text, pos)
            out.append(val)
        elif ch == "$" and pos + 1 < n and text[pos + 1] == '"':
            quoted = True
            val, pos = _scan_double_quote(text, pos + 1, None)
            out.append(val)
        elif ch == "\\":
            if pos + 2 < n and text[pos + 1] == "\r" and text[pos + 2] == "\n":
                pos += 3
                continue
            if pos + 1 < n and text[pos + 1] == "\n":
                pos += 2
                continue
            quoted = True
            if pos + 1 < n:
                out.append(text[pos + 1])
                pos += 2
            else:
                pos += 1
        else:
            out.append(ch)
            pos += 1
    delim = "".join(out)
    if not delim:
        raise ValueError("missing heredoc delimiter")
    return delim, quoted, pos
def _consume_heredoc_bodies(text: str, pos: int, pending: list[_Heredoc]) -> int:
    """Consume queued heredoc bodies starting immediately after a newline."""
    n = len(text)
    for hd in pending:
        lines: list[str] = []
        while pos < n:
            nl = text.find("\n", pos)
            if nl == -1:
                line = text[pos:]
                pos = n
                has_nl = False
            else:
                line = text[pos:nl]
                pos = nl + 1
                has_nl = True
            stripped = line.lstrip("\t") if hd.strip_tabs else line
            if stripped == hd.delimiter:
                hd.closed = True
                break
            lines.append((stripped if hd.strip_tabs else line) + ("\n" if has_nl else ""))
        hd.body = "".join(lines)
    pending.clear()
    return pos
def _peek_fd_redir(text: str, pos: int) -> int | None:
    """If text[pos:] starts with optional digits followed by '<' or '>' (not '<('/'>('), return operator index."""
    n = len(text)
    idx = pos
    while idx < n and text[idx].isdigit():
        idx += 1
    if idx < n and text[idx] in "<>":
        if idx == pos and idx + 1 < n and text[idx + 1] == "(":
            return None
        return idx
    return None
def _consume_function_name(text: str, pos: int, cmd_subs: list[str] | None) -> int:
    """Skip the name in ``function name`` / ``function name()`` so the body is parsed."""
    n = len(text)
    while pos < n and text[pos] in " \t":
        pos += 1
    if pos < n and text[pos] not in "\n;&|(){}<>#":
        _, pos, _, _ = _read_shell_word(text, pos, cmd_subs)
    return pos
def _consume_optional_coproc_name(text: str, pos: int, cmd_subs: list[str] | None) -> int:
    """Skip ``NAME`` only in ``coproc NAME { ... }``. A simple command keeps its first word."""
    n = len(text)
    while pos < n and text[pos] in " \t":
        pos += 1
    if pos >= n or text[pos] in "\n;&|(){}<>#":
        return pos
    _, next_pos, quoted, _mask = _read_shell_word(text, pos, None)
    look = next_pos
    while look < n and text[look] in " \t":
        look += 1
    if quoted or look >= n or text[look] != "{":
        return pos
    _, pos, _, _ = _read_shell_word(text, pos, cmd_subs)
    return pos
