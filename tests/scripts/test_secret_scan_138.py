"""#138: a token expression is not a password, and a deleted line does not stay red."""

from __future__ import annotations

import importlib.util
import subprocess  # nosec B404 - git init on a temp fixture only
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import rules_root  # noqa: E402
CREDENTIAL = 'password = "p@ssw0rd-value"'  # nosec B105 - synthetic test value

def _load(name: str):
    path = rules_root(ROOT) / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"ce_{name}_138", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def _git(cwd: Path, *args: str) -> None:
    subprocess.run(  # nosec B603 B607 - fixed git argv on a temp fixture, no shell
        ["git", "-c", "user.email=t@example.com", "-c", "user.name=Tester", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )

class SecretAssignmentTest(unittest.TestCase):
    def setUp(self):
        self.rules = _load("delegation_cycle")

    def test_token_expression_is_not_a_password(self):
        result = self.rules.evaluate_secrets_text("token = entry[1:]\n", kind="commit")
        self.assertNotIn("password-in-commit", result["hits"])

    def test_token_colon_does_not_capture_the_next_line(self):
        text = 'if not token or "/" in token:\ncontinue\n'
        result = self.rules.evaluate_secrets_text(text, kind="commit")
        self.assertNotIn("password-in-commit", result["hits"])

    def test_credential_looking_value_still_matches(self):
        result = self.rules.evaluate_secrets_text(CREDENTIAL + "\n", kind="commit")
        self.assertIn("password-in-commit", result["hits"])
        numbered = self.rules.evaluate_secrets_text("password = hunter2\n", kind="commit")
        self.assertIn("password-in-commit", numbered["hits"])

    def test_alphabetic_password_and_token_literals_still_match(self):
        for line in ("password = letmein\n", "token = supersecret\n", "PASSWORD=supersecret\n", "token = superSecret\n", 'password = "letmein"\n', ):
            result = self.rules.evaluate_secrets_text(line, kind="commit")
            self.assertIn("password-in-commit", result["hits"], line)

    def test_ordinary_identifiers_are_not_secrets(self):
        for line in ("password = None\n", "password = self\n", "token = response\n", "token = entry\n", ):
            result = self.rules.evaluate_secrets_text(line, kind="commit")
            self.assertNotIn("password-in-commit", result["hits"], line)

    def test_the_rule_source_does_not_contain_a_secret_assignment(self):
        source = (rules_root(ROOT) / "delegation_cycle.py").read_text(encoding="utf-8")
        result = self.rules.evaluate_secrets_text(source, kind="commit")
        self.assertNotIn("password-in-commit", result["hits"])

    def test_github_actions_and_template_expressions_allow_contexts_and_block_literals(self):
        safe_lines = (
            "          token: ${{ secrets.BOT_TOKEN }}\n",
            "          token: ${{ secrets['BOT_TOKEN'] }}\n",
            "          token: ${{ secrets['OAUTH2_TOKEN'] }}\n",
            "          token: ${{ env['GH_TOKEN'] }}\n",
            '          token: "Bearer ${{ secrets.GITHUB_TOKEN }}"\n',
            '          token: "${{ vars.PREFIX }}-${{ secrets.TOKEN }}"\n',
            "          token: ${{ format('Bearer {0}', secrets.API_TOKEN) }}\n",
            "          token: ${{ format('{0}.{1}', secrets.A, secrets.B) }}\n",
            "          token: ${{ join(secrets.TOKENS, ',') }}\n",
            "          token: ${{ github.run_number > 1 && secrets.A || secrets.B }}\n",
            "          token: ${{ github.event_name == 'pull_request' && secrets.A || secrets.B }}\n",
            "token=${GITHUB_TOKEN:-}\n",
            "password: {{ .Values.password }}\n",
        )
        for line in safe_lines:
            result = self.rules.evaluate_secrets_text(line, kind="commit")
            self.assertNotIn("password-in-commit", result["hits"], line)

        bad_lines = (
            "          token: ${{ 'real_secret' }}\n",
            "          token: ${{ secrets.A || 'hunter2' }}\n",
            "          token: ${{ secrets.A || [hunter2] }}\n",
            "          token: ${{ secrets.A || [p@ssword!] }}\n",
            "          token: ${{ always() && [hunter2] }}\n",
            "          token: ${{ format('{0}', [hunter2]) }}\n",
            "          token: ${{ hunter2 }}\n",
            '          token: "${{ secrets.A }}leak"\n',
            "token=${TOK:-hunter2}\n",
            "token=${hunter2-x}\n",
            "token=${hunter2:-x}\n",
            "password: {{ hunter2-x }}\n",
            "token=${9-hunter2}\n",
            "token=${123hunter}\n",
            "password: {{ 123hunter }}\n",
        )
        for line in bad_lines:
            result = self.rules.evaluate_secrets_text(line, kind="commit")
            self.assertIn("password-in-commit", result["hits"], line)

    def test_nested_code_expressions_types_and_comparisons_without_hiding_real_secrets(self):
        safe_lines = (
            "            String token = stripQuotes(lines.get(index).strip());\n",
            'token = os.environ.get("K", "").strip()\n',
            'token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()\n',
            'token = (completed.stdout or "").strip()\n',
            'token = value.get("hostToken") if isinstance(value, dict) else None\n',
            'if "x-access-token:" in lowered:\n',
            "token = new TokenSupplier(cfg, logger);\n",
            'token = (String) env.get("T");\n',
            'token = (String)env.get("T");\n',
            'token = "Bearer " + access_token;\n',
            "token = f\"{x['a:b']}\"\n",
            "token = getToken() as string | 123\n",
            "token: str = getToken()\n",
            "token: Optional<String> = getToken()\n",
            "token = (os.environ.get('K'))\n",
            "token = user?.getToken()\n",
            "token = cfg?.auth?.token\n",
            "token: str?\n",
            'token = mode == "prod" ? env.A : env.B\n',
            "token = a ? b ? c : d : e\n",
            "token = getToken() as string\n",
            "foo(token=None,user=1)\n",
            "token = getToken()//comment\n",
            'token = "";\n',
            'if token == "hunter2":\n',
            "token: str | None\n",
        )
        for line in safe_lines:
            result = self.rules.evaluate_secrets_text(line, kind="commit")
            self.assertNotIn("password-in-commit", result["hits"], line)

        bad_lines = (
            'q = \'"\'; password = "hunter2"\n',
            'print("it\'s", password=\'hunter2\')\n',
            'const re = /"/; const password = "hunter2";\n',
            "password = **hunter2\n",
            "# auth: token = Bearer mySecretToken123\n",
            "// auth: token = Bearer mySecretToken123\n",
            "`auth` token = Bearer mySecretToken123\n",
            'x = "`"; token = Bearer mySecretToken123\n',
            "len=${#arr}; token = Bearer mySecretToken123\n",
            "password = {P@SSW0RD!}\n",
            'password = {"USER": "ADMIN", "PASS": "S3CR3T!"}\n',
            "password = {my secret pass!}\n",
            'token = f"{x:hunter2}"\n',
            'token = f"{x!r:p@ssw0rd-value}"\n',
            'token = f"{x}" + "p@ssword_secret"\n',
            'token = f"{x}" "super-secret-value"\n',
            'token = f"{x}" || "p@ssword!"\n',
            'password = f"my$ecret!{x}"\n',
            'password = (\n    f"{x}"\n    "my_p@ssword_secret"\n)\n',
            'password = Secret(b"hunter2")\n',
            'password = Secret(r"p@ssw0rd-value")\n',
            'password = sub(b"letmein")\n',
            'password = Secret("HUNTER2")\n',
            'token = os.environ.get("K", "FALLBACK_SECRET_123")\n',
            'password = str("hunter2".strip())\n',
            'password = Secret("hunter2" + x)\n',
            'password = Secret("hunter2" or x)\n',
            'password = str(b"hunter2".decode())\n',
            "password = hunter2?x:y\n",
            'password = "hunter2"?a:b\n',
            "password = p@ssw0rd?env.A:env.B\n",
            "password = foo.hunter2\n",
            "password = )hunter2\n",
            "password = ;hunter2\n",
            'password: str = "hunter2"\n',
            'token = getToken(); password = "hunter2"\n',
            'token = env.A || "hunter2"\n',
            'token = ("hunter2")\n',
            "password = (hunter2)\n",
            "password = (p@ssw0rd-value)\n",
            "token = (supersecret)\n",
            "password = (String) (hunter2)\n",
            "token = env.A || (hunter2)\n",
            "password = (hunter2) getToken()\n",
            'password = format("hunter2")\n',
            'password = Secret("hunter2")\n',
            'token = os.environ.get("K", "hunter2")\n',
            "password = hunter2()\n",
            "password = hunter2.com\n",
            "password = hunter2.txt\n",
            "password = supersecret.strip()\n",
            "token: c2VjcmV0MTIzNA=\n",
            "password: hunter2=\n",
            "password: hunter2=None\n",
            'password = """\nhunter2\n"""\n',
            "password = '''\nhunter2\n'''\n",
            'token = "hunt" + "er2"\n',
            'password = "p@ssw0rd-value";\n',
        )
        for line in bad_lines:
            result = self.rules.evaluate_secrets_text(line, kind="commit")
            self.assertIn("password-in-commit", result["hits"], line)

class RemovedCommitLineTest(unittest.TestCase):
    def test_add_then_delete_does_not_stay_red(self):
        boundary = _load("operation_boundary")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _git(root, "init", "-q", "-b", "main")
            source = root / "src" / "Main.java"
            source.parent.mkdir(parents=True)
            source.write_text("class Main {}\n", encoding="utf-8")
            _git(root, "add", "src/Main.java")
            _git(root, "commit", "-q", "-m", "init")
            source.write_text("class Main {\n    " + CREDENTIAL + ";\n}\n", encoding="utf-8", )
            _git(root, "add", "src/Main.java")
            _git(root, "commit", "-q", "-m", "add secret")
            self.assertIn("password-in-commit", boundary.committed_secret_failures(root))
            source.write_text("class Main {}\n", encoding="utf-8")
            _git(root, "add", "src/Main.java")
            _git(root, "commit", "-q", "-m", "remove secret")
            self.assertEqual([], boundary.committed_secret_failures(root))

if __name__ == "__main__":
    unittest.main()

class CredentialFillFalsePositiveTest(unittest.TestCase):
    def test_git_credential_fill_python_parsing_is_allowed(self):
        boundary = _load("operation_boundary")
        cmd = ("git credential fill\n" "if line.startswith('password='):\n" "    pwd = line.split('=', 1)[1]\n")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _git(root, "init", "-q", "-b", "main")
            result = boundary.command_blocks(root, cmd)
            self.assertNotIn("password-in-command", result)

    def test_git_credential_fill_split_field_name_is_allowed(self):
        boundary = _load("operation_boundary")
        cmd = ("git credential fill\n" "field = 'pass' + 'word='\n" "if line.startswith(field):\n" "    value = line.split('=', 1)[1]\n")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _git(root, "init", "-q", "-b", "main")
            result = boundary.command_blocks(root, cmd)
            self.assertNotIn("password-in-command", result)

    def test_git_credential_fill_with_print_is_still_refused(self):
        boundary = _load("operation_boundary")
        cmd = ("git credential fill\n" "echo password=hunter2\n")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _git(root, "init", "-q", "-b", "main")
            result = boundary.command_blocks(root, cmd)
            self.assertIn("password-in-command", result)

    def test_git_credential_fill_with_real_token_is_still_refused(self):
        boundary = _load("operation_boundary")
        cmd = ("git credential fill\n" "if line.startswith('password='):\n" "    pwd = 'ghp_1234567890abcdef'\n")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _git(root, "init", "-q", "-b", "main")
            result = boundary.command_blocks(root, cmd)
            self.assertIn("secret-in-command", result)

    def test_curl_password_in_command_is_still_refused(self):
        boundary = _load("operation_boundary")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _git(root, "init", "-q", "-b", "main")
            result = boundary.command_blocks(root, "curl -u user --password=hunter2 https://example.com")
            self.assertIn("password-in-command", result)
