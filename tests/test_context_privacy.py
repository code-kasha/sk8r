"""
Written by: Gemini 4 Neon
Reviewed by: Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/context.md
"""

from __future__ import annotations

import ctypes
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.cli import EXIT_OK, main
from sk8r.context import ContextOptions, build_project_context, context_to_dict, scrub_paths
from sk8r.core.project import Project
from sk8r.handoff import open_handoff_service


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _init_repo_with_policy(root: Path) -> None:
    _git(root, "init")
    _git(root, "config", "user.name", "Tester")
    _git(root, "config", "user.email", "tester@example.com")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    (root / "sk8r.toml").write_text(
        'schema_version = 1\n\n[project]\nname = "priv-proj"\n\n'
        '[agents]\nleads = ["lead-1"]\nagreement = "AGENTS.md"\n\n'
        '[teammates.lead-1]\ndisplay_name = "Lead One"\nmodel = "lead-1"\n',
        encoding="utf-8",
    )
    _git(root, "add", "AGENTS.md", "sk8r.toml")
    _git(root, "commit", "-m", "init policy")


def _windows_short_name(path: Path) -> str | None:
    if os.name != "nt":
        return None
    buf = ctypes.create_unicode_buffer(512)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, len(buf))
    if length <= 0 or length >= len(buf):
        return None
    short_name = Path(buf.value).name
    return short_name if short_name and short_name != path.name else None


class ContextPrivacyTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_context_privacy_redaction_symlinks_and_local_mode(self) -> None:
        root, state = self.base / "priv", self.base / "priv-state"
        root.mkdir()
        _init_repo_with_policy(root)
        secret_name = "super-secret-client.local.json"
        (root / ".env").write_text("API_KEY=do-not-leak\n", encoding="utf-8")
        (root / secret_name).write_text('{"token":"abc"}\n', encoding="utf-8")
        _git(root, "add", ".env")

        code, out, err = _run_cli(["--project", str(root), "--state-dir", str(state), "context", "--json"])
        self.assertEqual(code, EXIT_OK, err)
        data = json.loads(out)
        self.assertFalse(data["health"]["is_healthy"])
        first_finding = data["health"]["findings"][0]
        self.assertEqual((first_finding["group"], first_finding["code"], first_finding["path"]), ("broken", "private.staged", None))
        self.assertTrue(all(x not in out for x in (".env", secret_name, "API_KEY", str(root))))
        self.assertIn(("health", "redacted"), {(o["section"], o["reason"]) for o in data["omissions"]})

        priv_cfg_root = self.base / "priv-cfg"
        priv_cfg_root.mkdir()
        (priv_cfg_root / ".env").write_text("## Pulse\n- [x] SECRET_TOKEN_123\n", encoding="utf-8")
        (priv_cfg_root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "bad"\nplan = ".env"\nlog = ".env"\n',
            encoding="utf-8",
        )
        _, out2, _ = _run_cli(["--project", str(priv_cfg_root), "--state-dir", str(self.base / "s2"), "context", "--json"])
        data2 = json.loads(out2)
        self.assertEqual((data2["pulse"]["available"], data2["pulse"]["plan_exists"], data2["pulse"]["state"]), (False, None, "redacted"))
        self.assertEqual((data2["log"]["available"], data2["log"]["log_exists"]), (False, None))
        self.assertEqual((data2["project"]["plan_path"], data2["project"]["log_path"]), ("[redacted]", "[redacted]"))
        self.assertFalse(data2["health"]["is_healthy"])
        self.assertTrue(all(x not in out2 for x in ("SECRET_TOKEN_123", ".env")))
        doctor_report = Project(priv_cfg_root, state_dir=self.base / "s2").doctor.run(quick=True)
        priv_findings = [f for f in doctor_report.findings if f.code == "records.private_path"]
        self.assertTrue(priv_findings and all(f.fix_hint for f in priv_findings))

        custom_root = self.base / "custom-state-proj"
        custom_root.mkdir()
        custom_state = custom_root / "my-private-state"
        custom_state.mkdir()
        (custom_state / "TODO.md").write_text("## Pulse\n- [x] PRIVATE_STATE_LEAK\n", encoding="utf-8")
        (custom_root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "cs"\nplan = "my-private-state/TODO.md"\n',
            encoding="utf-8",
        )
        _, out_cs, _ = _run_cli(["--project", str(custom_root), "--state-dir", str(custom_state), "context", "--json"])
        self.assertTrue(all(x not in out_cs for x in ("PRIVATE_STATE_LEAK", "my-private-state")))

        outside = self.base / "outside.md"
        outside.write_text("## Pulse\n- Next: OUTSIDE_LEAK\n", encoding="utf-8")
        sym_root = self.base / "sym-root"
        sym_root.mkdir()
        try:
            os.symlink(outside, sym_root / "TODO.md")
        except OSError:
            pass
        else:
            _, out_sym, _ = _run_cli(["--project", str(sym_root), "--state-dir", str(self.base / "s3"), "context", "--json"])
            self.assertNotIn("OUTSIDE_LEAK", out_sym)
            self.assertNotIn(str(sym_root), out_sym)
            self.assertEqual(json.loads(out_sym)["pulse"]["state"], "error")

        local_root, local_state = self.base / "local-proj", self.base / "local-state"
        local_root.mkdir()
        code_setup, _, err_setup = _run_cli(
            ["--project", str(local_root), "--state-dir", str(local_state), "setup", "apply", "--mode", "local", "--yes"]
        )
        self.assertEqual(code_setup, EXIT_OK, err_setup)
        _run_cli(["--project", str(local_root), "--state-dir", str(local_state), "pulse", "set", "--next", "Local step"])
        _run_cli(["--project", str(local_root), "--state-dir", str(local_state), "log", "append", "Local note"])
        code_ctx, out_ctx, err_ctx = _run_cli(
            ["--project", str(local_root), "--state-dir", str(local_state), "context", "--json"]
        )
        self.assertEqual(code_ctx, EXIT_OK, err_ctx)
        local_data = json.loads(out_ctx)
        self.assertEqual((local_data["project"]["mode"], local_data["pulse"]["next_step"]), ("local", "Local step"))
        self.assertEqual(len(local_data["log"]["entries"]), 1)
        self.assertEqual(list(local_root.iterdir()), [])
        self.assertFalse((local_state / "pulse_notices.json").exists())

    def test_context_blocks_windows_path_aliases_for_private_files(self) -> None:
        plain, plain_state = self.base / "win-alias-plain", self.base / "win-alias-plain-state"
        plain.mkdir()
        env_file = plain / ".env"
        env_file.write_text("## Pulse\n- [x] ALIAS_SECRET_ENV\n", encoding="utf-8")
        sec_file = plain / "secrets.json"
        sec_file.write_text("## Pulse\n- [x] ALIAS_SECRET_JSON\n", encoding="utf-8")
        aliases = [".env ", ".env::$DATA", "secrets.json.", "secrets.json "]
        for short in (_windows_short_name(env_file), _windows_short_name(sec_file)):
            if short:
                aliases.append(short)

        for alias in aliases:
            with self.subTest(alias=alias):
                (plain / "sk8r.toml").write_text(
                    f'schema_version = 1\n[project]\nname = "alias-test"\nplan = "{alias}"\nlog = "{alias}"\n',
                    encoding="utf-8",
                )
                brief = build_project_context(Project(plain, state_dir=plain_state))
                dumped = json.dumps(context_to_dict(brief))
                self.assertEqual((brief.pulse.available, brief.pulse.plan_exists, brief.pulse.state), (False, None, "redacted"))
                self.assertEqual((brief.log.available, brief.log.log_exists), (False, None))
                self.assertEqual((brief.project.plan_path, brief.project.log_path), ("[redacted]", "[redacted]"))
                self.assertFalse(brief.health.is_healthy)
                self.assertIn("records.private_path", {f.code for f in brief.health.findings})
                self.assertTrue(all(s not in dumped for s in ("ALIAS_SECRET_ENV", "ALIAS_SECRET_JSON", alias)))

        root, state = self.base / "win-alias", self.base / "win-alias-state"
        root.mkdir()
        _git(root, "init")
        _git(root, "remote", "add", "origin", "https://user:SECRET_REMOTE_TOKEN@example.com/r.git")
        local_proj = Project(root, local_mode=True)
        local_proj.records().append_log("SECRET_STATE_LOG", actor="tester")
        open_handoff_service(local_proj).create(from_actor="a", summary="SECRET_LOCAL_HANDOFF")

        git_aliases = [".git.", ".git::$INDEX_ALLOCATION"]
        git_short = _windows_short_name(root / ".git")
        if git_short:
            git_aliases.append(git_short)
        for g_alias in git_aliases:
            for target_log in (f"{g_alias}/config", f"{g_alias}/sk8r/log.md"):
                with self.subTest(git_alias=g_alias, target_log=target_log):
                    (root / "sk8r.toml").write_text(
                        f'schema_version = 1\n[project]\nname = "git-alias"\n'
                        f'log = "{target_log}"\nhandoffs = "{g_alias}/sk8r/.sk8r/handoffs"\n',
                        encoding="utf-8",
                    )
                    brief = build_project_context(Project(root, state_dir=state))
                    dumped = json.dumps(context_to_dict(brief))
                    self.assertEqual((brief.log.available, brief.log.log_exists), (False, None))
                    self.assertEqual((brief.handoffs.available, brief.handoffs.open_count), (False, None))
                    self.assertFalse(brief.health.is_healthy)
                    self.assertTrue(
                        all(s not in dumped for s in ("SECRET_REMOTE_TOKEN", "SECRET_STATE_LOG", "SECRET_LOCAL_HANDOFF"))
                    )

    def test_context_scrubs_windows_error_paths_and_bounds_long_missing_paths(self) -> None:
        root, state = self.base / "err-scrub-root", self.base / "err-scrub-state"
        root.mkdir()
        (root / "TODO.md").write_text("## Pulse\n- Next: X\n", encoding="utf-8")
        (root / "log.md").write_text("- 2026-12-26T00:00:00Z | r1 | a | ok\n", encoding="utf-8")

        real_open = Path.open

        def deny_records(path_self: Path, *args: Any, **kwargs: Any) -> Any:
            if path_self.name in ("TODO.md", "log.md"):
                raise PermissionError(13, "Permission denied", str(path_self))
            return real_open(path_self, *args, **kwargs)

        with mock.patch.object(Path, "open", deny_records):
            brief = build_project_context(Project(root, state_dir=state))
        payload = context_to_dict(brief)
        dumped = json.dumps(payload)
        self.assertNotIn(self.base.name, dumped)
        self.assertNotIn("err-scrub-root", json.dumps(payload["omissions"]))
        self.assertNotIn("err-scrub-root", json.dumps(payload["health"]))
        self.assertIn("<project>", json.dumps(payload["omissions"]))
        self.assertIn("<project>", json.dumps(payload["health"]))

        long_rel = ("a" * 5000) + ".md"
        (root / "sk8r.toml").write_text(
            f'schema_version = 1\n[project]\nname = "long-missing"\nplan = "{long_rel}"\nlog = "{long_rel}"\n',
            encoding="utf-8",
        )
        opts = ContextOptions(max_line_chars=120)
        brief_long = build_project_context(Project(root, state_dir=state), options=opts)
        self.assertEqual((brief_long.project.plan_path, brief_long.project.log_path), ("[omitted]", "[omitted]"))
        for item in brief_long.omissions:
            self.assertLessEqual(len(item.detail), 120)
            self.assertNotIn("a" * 100, item.detail)

        unc_root = Path(r"\\srv\share\acct\proj")
        unc_state = Path(r"\\srv\share\acct\state")
        unc_err = str(PermissionError(13, "Permission denied", r"\\srv\share\acct\proj\log.md"))
        scrubbed_unc = scrub_paths(unc_err, project_root=unc_root, state_dir=unc_state, max_chars=160)
        self.assertIn("<project>", scrubbed_unc)
        self.assertTrue(all(x not in scrubbed_unc for x in ("srv", "share", "acct")))


if __name__ == "__main__":
    unittest.main()
