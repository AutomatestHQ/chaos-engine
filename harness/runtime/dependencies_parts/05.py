from __future__ import annotations
def remove(
    runtime: Path,
    specification: dict[str, object],
    removal_path: Path | None = None,
    already_locked: bool = False,
) -> None:
    runtime = runtime.absolute()
    removing = removal_path or runtime.with_name(f"{runtime.name}.removing")
    with (nullcontext() if already_locked else runtime_lock(runtime)):
        if is_link_or_reparse(runtime) or is_link_or_reparse(removing):
            raise ValueError("dependency removal path is a link or reparse point")
        if removal_path is None and runtime.exists() and removing.exists():
            raise ValueError(f"dependency removal collision: {removing}")
        if removal_path is None and runtime.exists():
            receipt = read_receipt(runtime)
            verify_receipt(runtime, receipt, specification)
            runtime.replace(removing)
        elif not removing.exists():
            return
        if not any(removing.iterdir()):
            removing.rmdir()
            return
        receipt = read_receipt(removing)
        if removal_path is not None or not runtime.exists():
            verify_receipt_integrity(receipt)
        else:
            verify_receipt(removing, receipt, specification)
        ownership = normalized_ownership_record(receipt["ownership"])
        files = ownership.get("files") if isinstance(ownership, dict) else None
        directories = ownership.get("directories") if isinstance(ownership, dict) else None
        links = ownership.get("links", []) if isinstance(ownership, dict) else None
        if (
            not isinstance(files, dict)
            or not isinstance(directories, list)
            or not valid_link_records(links)
        ):
            raise ValueError("dependency removal ownership record is invalid")
        expected_links = {item["path"]: item["target"] for item in links}
        entries = runtime_entries(removing)
        present_links = {
            path.relative_to(removing).as_posix(): os.readlink(path)
            for path in entries
            if path.is_symlink()
        }
        if not set(present_links) <= set(expected_links) or any(
            expected_links[path] != target for path, target in present_links.items()
        ):
            raise ValueError("dependency removal link ownership drift detected")
        present = {
            path.relative_to(removing).as_posix()
            for path in entries
            if not is_link_or_reparse(path) and path.is_file()
        }
        generated_files = {
            relative for relative in present if is_generated_python_cache(relative)
        }
        allowed = set(files) | generated_files | {RECEIPT_NAME}
        if not present <= allowed:
            raise ValueError("dependency removal contains an unowned file")
        for relative in sorted(present - {RECEIPT_NAME}):
            path = removing / relative
            if relative not in generated_files and sha256(path) != files[relative]:
                raise ValueError("dependency removal ownership drift detected")
            path.unlink()
        for relative in sorted(present_links):
            (removing / relative).unlink()
        present_directories = {
            path.relative_to(removing).as_posix()
            for path in entries
            if not is_link_or_reparse(path) and path.is_dir()
        }
        expected_directories = set(directories) | {
            relative
            for relative in present_directories
            if is_generated_python_cache(relative, directory=True)
        }
        if not present_directories <= expected_directories:
            raise ValueError("dependency removal directory ownership drift detected")
        for directory in sorted(
            (
                path
                for path in entries
                if not is_link_or_reparse(path) and path.is_dir()
            ),
            key=lambda path: len(path.parts),
            reverse=True,
        ):
            directory.rmdir()
        (removing / RECEIPT_NAME).unlink()
        removing.rmdir()
def prepare_remove(runtime: Path, specification: dict[str, object]) -> Path:
    runtime = runtime.absolute()
    removing = runtime.with_name(f"{runtime.name}.removing")
    with runtime_lock(runtime):
        if is_link_or_reparse(runtime) or is_link_or_reparse(removing):
            raise ValueError("dependency removal path is a link or reparse point")
        if removing.exists():
            raise ValueError(f"dependency removal collision: {removing}")
        verify_receipt(runtime, read_receipt(runtime), specification)
        runtime.replace(removing)
    return removing
def cancel_remove(runtime: Path) -> None:
    runtime = runtime.absolute()
    removing = runtime.with_name(f"{runtime.name}.removing")
    with runtime_lock(runtime):
        if runtime.exists() or not removing.exists():
            raise ValueError("dependency removal cannot be cancelled")
        verify_receipt(removing, read_receipt(removing))
        removing.replace(runtime)
def finalize_remove(runtime: Path, specification: dict[str, object]) -> None:
    removing = runtime.absolute().with_name(f"{runtime.name}.removing")
    remove(runtime, specification, removal_path=removing)
def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("command", choices=("doctor", "repair", "upgrade"))
    result.add_argument("--runtime", required=True, type=Path)
    result.add_argument(
        "--specification", type=Path, default=_specification_path()
    )
    return result
def main() -> int:
    args = parser().parse_args()
    try:
        if args.command == "doctor":
            with runtime_lock(args.runtime.absolute()):
                result = doctor(
                    args.runtime,
                    specification=load_specification(args.specification),
                )
        else:
            result = repair(
                args.runtime,
                load_specification(args.specification),
                force=args.command == "upgrade",
            )
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0
if __name__ == "__main__":
    if sys.argv[1:2] == [MEMPALACE_INDEX_SUBCOMMAND]:
        raise SystemExit(mempalace_index_entry(sys.argv[1:]))
    raise SystemExit(main())
