---
name: ast-codemod
description: Use when scanning or rewriting code with structural AST rules.
license: MIT
---

# AST codemod

Opt-in scan and dry-run rewrite. Run `python3 addons/ast-codemod/scripts/ast_codemod_ctl.py --scan`.
For Python 3.14 intra-function taint (`source -> sanitizer -> sink`) and `$X == $X` metavariable checks (plus optional BYO `opengrep` subprocess over in-house MIT/Apache-2.0 YAML rules only; `semgrep-rules` v1.0 and cloud login firewalled), use `harness/tools/taint_ast_scan.py`.
