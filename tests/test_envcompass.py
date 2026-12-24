import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from envcompass.declarations import actions_versions, docker_versions, env_ignore_rule
from envcompass.doctor import audit
from envcompass.tree import MAX_BYTES, MAX_WORKFLOWS, SafeTree, Skipped
from envcompass.versions import node_range, overlaps, pin, python_range


ROOT = Path(__file__).resolve().parents[1]


class VersionsTests(unittest.TestCase):
    def assertAllows(self, parser, requirement, included=(), excluded=()):
        scopes = parser(requirement)
        self.assertIsNotNone(scopes)
        for version in included:
            with self.subTest(requirement=requirement, version=version):
                self.assertTrue(overlaps(scopes, pin(version)))
        for version in excluded:
            with self.subTest(requirement=requirement, version=version):
                self.assertFalse(overlaps(scopes, pin(version)))

    def test_partial_pin_overlaps_possible_patch_not_other_minor(self):
        self.assertAllows(python_range, ">=3.12.4,<3.13", ["3.12", "3.12.4"], ["3.11", "3.12.3", "3.13"])

    def test_python_compatible_release_and_zero_padding(self):
        self.assertAllows(python_range, "~=3.12.2,!=3.12.3", ["3.12.2", "3.12.5"], ["3.12.1", "3.12.3", "3.13"])
        self.assertAllows(python_range, "==3.12", ["3.12.0"], ["3.12.1"])

    def test_python_wildcard_exclusion(self):
        self.assertAllows(python_range, ">=3.10, !=3.11.*, <4", ["3.10.9", "3.12"], ["3.9", "3.11.4", "4.0"])

    def test_node_or_and_x_ranges(self):
        self.assertAllows(node_range, "18.x || >=20 <23", ["18.1", "20.5", "22.0"], ["17", "19", "23"])
        self.assertAllows(node_range, "20.x.x", ["20.1"], ["21.0"])
        self.assertAllows(node_range, "<=20.1", ["20.1.5"], ["20.2"])
        self.assertAllows(node_range, ">20", ["21.0"], ["20.15"])

    def test_node_tilde_and_caret_zero(self):
        self.assertAllows(node_range, "~ 20.2", ["20.2.9"], ["20.1", "20.3"])
        self.assertAllows(node_range, "^0.2.1", ["0.2.1", "0.2.9"], ["0.2.0", "0.3"])
        self.assertAllows(node_range, "^0.0.4", ["0.0.4"], ["0.0.3", "0.0.5"])
        self.assertAllows(node_range, "^0.0", ["0.0.8"], ["0.1"])

    def test_node_hyphen_inclusive_end_and_range_limit(self):
        self.assertAllows(node_range, "20.1 - 22.2", ["20.1.4", "22.2.9"], ["20.0.1", "22.3.0"])
        self.assertEqual(node_range(">=22 <22"), [])
        self.assertIsNone(node_range("20 ||"))

    def test_complex_or_prerelease_syntax_is_not_guessed(self):
        for value in ("lts/*", "node", "22.0.0-rc.2", "${{ matrix.node }}", "20.x.3"):
            self.assertIsNone(node_range(value))
        for value in ("==3.13.0rc1", ">=1!3.12", "3.12", "==3.12+cpython"):
            self.assertIsNone(python_range(value))


class DeclarationTests(unittest.TestCase):
    def test_docker_recognizes_official_static_base_and_ignores_shell_heredoc(self):
        contents = (
            "# FROM node:21\n"
            "FROM --platform=linux/amd64 docker.io/library/python:3.12-slim AS build\n"
            "RUN <<'SCRIPT'\nFROM python:2.7\nSCRIPT\n"
            "FROM example.org/python:3.13\n"
            "FROM node:lts\nFROM python:3.13.0-rc.2\nFROM node:22.0-alpine3.21\n"
        )
        self.assertEqual(list(docker_versions(contents)),
                         [("python", "3.12", 2), ("node", "", 7), ("python", "", 8), ("node", "22.0", 9)])

    def test_docker_multiple_heredocs_skip_all_bodies(self):
        contents = "FROM node:22\nRUN <<SCRIPT1 <<SCRIPT2\necho hello\nSCRIPT1\nFROM node:18\nSCRIPT2\nFROM node:24\n"
        self.assertEqual(list(docker_versions(contents)), [("node", "22", 1), ("node", "24", 7)])

    def test_docker_heredoc_continued_instruction_and_tab_stripping(self):
        contents = "\n".join((
            "FROM node:22",
            "RUN <<'FIRST' " + chr(92),
            "  <<-SECOND",
            "FROM node:18",
            "FIRST",
            "FROM python:2.7",
            "\tSECOND",
            "FROM python:3.12",
        ))
        self.assertEqual(list(docker_versions(contents)), [("node", "22", 1), ("python", "3.12", 8)])

    def test_yaml_with_before_uses_keeps_input_in_the_same_step(self):
        contents = (
            "steps:\n"
            "  - with:\n      node-version: 18\n    uses: actions/setup-node@v4\n"
            "  - name: Python\n    with:\n      python-version: '3.12'\n    uses: actions/setup-python@v5\n"
            "  - with:\n      node-version: 17\n"
        )
        self.assertEqual(list(actions_versions(contents)), [("node", "18", 3), ("python", "3.12", 7)])

    def test_yaml_uses_with_excludes_shell_and_separate_steps(self):
        contents = (
            "steps:\n"
            "  - run: |\n    echo keep inert\n    uses: actions/setup-node@v4\n"
            "      with:\n        node-version: '18'\n"
            "  - name: Python\n    uses: 'actions/setup-python@v5' # pinned action\n"
            "    with:\n      python-version: '3.12' # pin\n"
            "  - name: unrelated\n    with:\n      python-version: '2.7'\n"
        )
        self.assertEqual(list(actions_versions(contents)), [("python", "3.12", 10)])

    def test_yaml_flow_inputs_are_not_assumed_static(self):
        self.assertEqual(
            list(actions_versions("steps:\n  - uses: actions/setup-node@v4\n    with: {node-version: 22}\n")),
            [("node", "", 3)],
        )

    def test_gitignore_last_applicable_root_rule_wins(self):
        self.assertTrue(env_ignore_rule("*.env\n# !.env\nother/.env\n!.env.example\n"))
        self.assertFalse(env_ignore_rule(".env\n!/.env\n"))
        self.assertTrue(env_ignore_rule(".env\n!.env\n**/.env   \n"))
        self.assertFalse(env_ignore_rule(".env/\nsub/.env\n"))
        self.assertIsNone(env_ignore_rule(".env\n!.en[v]\n"))
        self.assertTrue(env_ignore_rule("!.en[v]\n/.env"))


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def put(self, rel, data):
        file = self.root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            file.write_bytes(data)
        else:
            file.write_text(data, encoding="utf-8")
        return file

    def codes(self):
        return {finding.code for finding in audit(self.root).findings}

    def test_empty_root_and_nested_manifest_not_scanned(self):
        self.put("nested/package.json", "bad JSON that is out of scope")
        self.assertEqual(self.codes(), {"NO_INPUTS"})

    def test_clean_mixed_language_project(self):
        self.put("package.json", '{"engines":{"node":"20 || 22"},"packageManager":"pnpm@9.0.1"}')
        self.put("pnpm-lock.yaml", "metadata only")
        self.put(".node-version", "22.2")
        self.put(".python-version", "3.12")
        self.put("pyproject.toml", '[project]\nrequires-python = ">=3.12,<4"\n')
        self.put("Dockerfile", "FROM python:3.12-slim")
        self.assertEqual(self.codes(), set())

    def test_manifest_validation_does_not_echo_content(self):
        raw = "UNIQUE_FAKE_VALUE_NEVER_ECHO"
        for invalid in (
            raw, '["' + raw + '"]', '{"engines":{},"engines":{}}',
            '{"pin":NaN}', b"[\xff", "[" * 1000 + "]" * 1000,
        ):
            with self.subTest(invalid=str(invalid)[:40]):
                self.put("package.json", invalid)
                report = audit(self.root)
                self.assertTrue(any(f.code in {"INVALID_MANIFEST", "INPUT_SKIPPED"} for f in report.findings))
                self.assertNotIn(raw, repr(report))

    def test_malformed_toml_and_empty_manifest_range(self):
        self.put("pyproject.toml", "[project")
        self.put("package.json", '{"engines":{"node":"<20 >=22"}}')
        self.assertEqual(self.codes(), {"INVALID_MANIFEST", "EMPTY_VERSION_RANGE"})

    def test_missing_manifests_only_when_declarations_imply_one(self):
        self.put(".node-version", "22")
        self.put("uv.lock", "not read")
        self.put("Pipfile.lock", "not read")
        self.assertEqual(self.codes(), {"MULTIPLE_LOCK_MANAGERS", "NODE_MANIFEST_MISSING", "PYTHON_MANIFEST_MISSING", "PIPFILE_MISSING"})
        self.put("requirements.txt", "not read")
        self.put("Pipfile", "not read")
        self.assertNotIn("PYTHON_MANIFEST_MISSING", self.codes())
        self.assertNotIn("PIPFILE_MISSING", self.codes())

    def test_manager_mismatch_severity_and_multiple_files_same_manager(self):
        self.put("package.json", '{"packageManager":"yarn@4.1.0"}')
        self.put("package-lock.json", "metadata only")
        self.put("npm-shrinkwrap.json", "same manager")
        self.assertEqual(self.codes(), {"MANAGER_LOCK_MISMATCH"})
        self.assertEqual(audit(self.root).exit_code(), 1)
        self.put("yarn.lock", "metadata only")
        report = audit(self.root)
        self.assertEqual(report.exit_code(), 0)
        self.assertEqual(report.exit_code(strict=True), 1)
        self.assertIn("MULTIPLE_LOCK_MANAGERS", self.codes())

    def test_dotenv_metadata_even_when_rules_negate(self):
        self.put(".env", "SYNTHETIC_SECRET_DO_NOT_DISPLAY=example")
        self.put(".env.example", "KEY=placeholder")
        self.put(".gitignore", ".env\n!/.env\n")
        original_open = os.open

        def forbid_env(file, *args, **kwargs):
            self.assertFalse(Path(file).name.startswith(".env"))
            return original_open(file, *args, **kwargs)

        with patch("os.open", side_effect=forbid_env):
            report = audit(self.root)
        self.assertEqual({f.code for f in report.findings}, {"ENV_IGNORE_NOT_SHOWN"})
        self.assertEqual(report.metadata_files, [".env", ".env.example"])
        self.assertNotIn("SYNTHETIC_SECRET_DO_NOT_DISPLAY", repr(report))
        self.put(".gitignore", ".env\n")
        self.assertEqual(self.codes(), {"ENV_IGNORE_RULE_PRESENT"})

    def test_secret_alias_is_not_opened_as_manifest(self):
        secret = self.put(".env", "SYNTHETIC_SECRET_DO_NOT_DISPLAY=example")
        try:
            os.link(secret, self.root / "package.json")
        except OSError:
            self.skipTest("hard links not available")
        report = audit(self.root)
        self.assertIn("INPUT_SKIPPED", {f.code for f in report.findings})
        self.assertNotIn("package.json", report.read_files)
        with self.assertRaises(Skipped):
            SafeTree(self.root).read(".env")

    def test_symlinked_ancestor_and_yaml_file_not_read(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "test.yml").write_text("never read", encoding="utf-8")
        try:
            (self.root / ".github").symlink_to(outside, target_is_directory=True)
            (self.root / "package.json").symlink_to(outside / "test.yml")
        except OSError:
            self.skipTest("symlinks not available or permitted")
        report = audit(self.root)
        self.assertEqual(report.read_files, [])
        self.assertEqual(sum(f.code == "INPUT_SKIPPED" for f in report.findings), 2)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO requires POSIX")
    def test_fifo_is_never_opened(self):
        os.mkfifo(self.root / "Dockerfile")
        self.assertEqual(self.codes(), {"INPUT_SKIPPED"})

    def test_bounds_and_deterministic_first_workflows(self):
        self.put("Dockerfile", b"#" * (MAX_BYTES + 1))
        for index in reversed(range(MAX_WORKFLOWS + 2)):
            self.put(f".github/workflows/test-{index:02}.yml", "# no setup")
        report = audit(self.root)
        self.assertEqual(len(report.read_files), MAX_WORKFLOWS)
        self.assertEqual(report.read_files, sorted(report.read_files))
        self.assertEqual({f.code for f in report.findings}, {"INPUT_SKIPPED", "WORKFLOW_LIMIT"})

    def test_infrastructure_only_warns_when_no_static_ci_channel_matches(self):
        self.put("Dockerfile", "FROM node:20\n")
        workflow = self.put(
            ".github/workflows/test.yml",
            "steps:\n  - with:\n      node-version: '22'\n    uses: actions/setup-node@v4\n",
        )
        report = audit(self.root)
        self.assertEqual({f.code for f in report.findings}, {"RUNTIME_DRIFT"})
        self.assertEqual(report.exit_code(), 0)
        self.assertEqual(report.exit_code(strict=True), 1)
        workflow.write_text(
            workflow.read_text(encoding="utf-8") +
            "  - uses: actions/setup-node@v4\n    with:\n      node-version: '20'\n",
            encoding="utf-8",
        )
        self.assertEqual(self.codes(), set())

    def test_ci_drift_evidence_and_dynamic_expression(self):
        self.put("package.json", '{"engines":{"node":">=22"}}')
        self.put(".node-version", "22")
        self.put(
            ".github/workflows/test.yml",
            "steps:\n  - uses: actions/setup-node@v4\n    with:\n      node-version: '20'\n"
            "  - uses: actions/setup-node@v4\n    with:\n      node-version: '${{ matrix.node }}'\n",
        )
        report = audit(self.root)
        self.assertEqual(report.exit_code(), 0)
        self.assertEqual(report.exit_code(strict=True), 1)
        self.assertEqual({f.code for f in report.findings}, {"VERSION_CONFLICT", "RUNTIME_DRIFT", "VERSION_NOT_EVALUATED"})
        self.assertTrue(any(".github/workflows/test.yml:4" in f.sources for f in report.findings))


class CLITests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", "-m", "envcompass", *args], cwd=ROOT, timeout=6,
            capture_output=True, text=True, check=False,
        )

    def test_readme_demo_text_and_json(self):
        expected = {"error": 2, "warning": 3, "info": 0}
        text = self.run_cli("examples/drift")
        self.assertEqual(text.returncode, 1)
        self.assertIn("2 errors, 3 warnings, 0 notes", text.stdout)
        encoded = self.run_cli("examples/drift", "--format", "json")
        self.assertEqual(encoded.returncode, 1)
        report = json.loads(encoded.stdout)
        self.assertEqual((report["schema_version"], report["exit_code"], report["summary"]), (1, 1, expected))

    def test_invalid_path_and_help(self):
        self.assertEqual(self.run_cli("--help").returncode, 0)
        bogus = self.run_cli("LICENSE", "--format", "json")
        self.assertEqual(bogus.returncode, 2)
        self.assertEqual(json.loads(bogus.stdout)["exit_code"], 2)

    def test_strict_warnings_default_non_fatal(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / ".node-version").write_text("22\n", encoding="utf-8")
            self.assertEqual(self.run_cli(root).returncode, 0)
            self.assertEqual(self.run_cli(root, "--strict").returncode, 1)


if __name__ == "__main__":
    unittest.main()
