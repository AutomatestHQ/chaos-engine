# MemPalace KG and tunnels

Scope a search with `--wing` and `--room`. Hybrid mode fuses ChromaDB ranks with `sqlite_exact` when `chroma.sqlite3` exists. `CHAOS_ENGINE_MEMPALACE_BACKEND=sqlite_exact` forces lexical search.

A triple is `subject --predicate--> object` with a `<path>::<Symbol>` anchor. `kg-add` can name the entity it supersedes so the old triple is closed. `tunnel` records that one room depends on another.
