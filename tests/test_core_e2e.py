"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-21
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from sk8r.core import (
    CommandSpec,
    CoreConnection,
    CoreGit,
    Extension,
    RecordsStore,
    SafeFileWriter,
    SettingSpec,
    SetupEngine,
    UndoStore,
)


def _init_repo_with_worktree(base: Path) -> Path:
    env = os.environ.copy()
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    main_repo = base / "main-repo"
    main_repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=main_repo, env=env, check=True, capture_output=True)
    cfg = main_repo / ".git" / "config"
    cfg.write_text(cfg.read_text(encoding="utf-8") + "\n[user]\n\tname = Test\n\temail = t@e.com\n", encoding="utf-8")
    (main_repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=main_repo, env=env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=main_repo, env=env, check=True, capture_output=True)
    wt = base / "build-copy"
    subprocess.run(["git", "worktree", "add", "-b", "core-wt", str(wt)], cwd=main_repo, env=env, check=True, capture_output=True)
    return wt


class CoreEndToEndTests(unittest.TestCase):
    def test_all_seven_core_parts_work_together_in_isolated_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wt = _init_repo_with_worktree(Path(td))
            git = CoreGit.discover(wt)
            self.assertTrue(git.info.is_worktree)

            writer = SafeFileWriter(wt)
            undo = UndoStore(wt, writer=writer)
            writer.set_commit_callback(lambda receipt: undo.record_receipt(receipt, command="core-e2e"))

            setup_engine = SetupEngine(wt, writer=writer, undo=undo)
            conn = CoreConnection(setup_engine=setup_engine)
            ext = Extension(
                name="demo-ext",
                commands=(CommandSpec(name="demo", summary="Demo", handler=lambda _: "ok"),),
                settings=(SettingSpec(section="demo", key="enabled", kind="bool", default=True, description="Enable"),),
                messages={"demo.01": "Demo ready: {name}"},
            )
            self.assertTrue(conn.register(ext))

            plan = setup_engine.plan_setup(mode="project", guard_choice="strict", project_name="demo")
            self.assertEqual(len(setup_engine.apply_setup(plan, confirmed=True).applied), 3)

            loaded = conn.settings.load(project_config_path=wt / "sk8r.toml")
            self.assertEqual(loaded.get("project", "name"), "demo")
            self.assertTrue(loaded.get("demo", "enabled"))

            records = RecordsStore(wt, writer=writer, catalogue=conn.catalogue)
            records.update_pulse(in_progress=["T1: verify core"], next_step="T2: hand off")
            records.append_log(message_id="demo.01", message_kwargs={"name": "demo"}, actor="neon")
            self.assertEqual(records.read_pulse(chat_id="e2e").in_progress, ("T1: verify core",))

            self.assertEqual(len(git.commit("Add sk8r core records", paths=["sk8r.toml", "TODO.md", "log.md"])), 40)
            self.assertTrue(git.status().is_clean)

            undo_res = undo.apply_undo(undo.plan_undo(), confirmed=True)
            self.assertGreaterEqual(undo_res.undone_count, 3)
            self.assertFalse((wt / "sk8r.toml").exists())
            self.assertEqual((wt / "README.md").read_text(encoding="utf-8"), "# Demo\n")


if __name__ == "__main__":
    unittest.main()
