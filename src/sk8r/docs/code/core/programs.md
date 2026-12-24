# Program lookup (`sk8r.core.programs`)

## Summary

`find_program()` finds the full path of a program that sk8r starts itself, such as Git or a truck's hook command. It takes the first match from the absolute folders on `PATH`, and it never returns a program that belongs to the project.

**Layout:** Single module (`programs.py`).

## Minimal runnable example

```python
from pathlib import Path

from sk8r.core.programs import find_program

print(find_program("git", project=Path(".")))
```

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `find_program` | `programs.py` | PROG-D1, Q1, Q2 |
| `project_folder` | `programs.py` | PROG-D2 |

## Conscious decisions

### PROG-D1: Start programs by their full path, from outside the project

- **Where:** `programs.py` (`find_program`), `git/runner.py` (`exec_git_raw`), each truck's Doctor check, and the OpenCode plugin (`trucks/opencode/config.py`).
- **Problem:** What a plain program name starts depends on the operating system, the Python version and the current folder.
- **Chosen design:** Look only in the absolute folders on `PATH`, in order. On Windows, a path without a drive isn't absolute. Skip a program when its folder, or any link on the way to it, is in the project or in the folder sk8r was started from. Return the full path, and `None` when nothing is left; callers report that and never fall back to the plain name. Folders are compared by identity, so other spellings of the same folder count too. The result isn't cached. `[Tested: test_git_calls_use_the_installed_git]` `[Tested: test_only_the_project_has_git]` `[Tested: test_truck_checks_skip_a_hook_program_from_the_project]` `[Tested: test_first_program_outside_the_project_wins]` `[Tested: test_an_entry_without_a_drive_is_skipped]`
- **Ruled out:** `shutil.which`, which follows different rules on each platform and Python version. An exception for a virtual environment inside the project: an agent that may edit the project could then change the hook that checks its edits.
- **Limits & failure modes:** sk8r installed only in the project's own `.venv` isn't found by Doctor or by the OpenCode plugin. Install it with `uv tool install` or `pipx`. The lookup covers what sk8r starts. Claude Code, Codex and Antigravity start the hook command named in their settings by their own rules. A folder on `PATH` that belongs to another project is used.

### PROG-D2: The outermost repository is the project

- **Where:** `programs.py` (`project_folder`).
- **Chosen design:** The outermost parent folder with `.git` is the project, so a submodule counts as part of the repository around it. Without one, it is the outermost folder with `sk8r.toml`, then the folder itself. A folder that contains the user's home folder is never a project, because people who keep their home folder in Git still need their own tools. Neither is the root of a drive. When the starting folder is the home folder, programs and links directly in it are still skipped, and its subfolders are used. `[Tested: test_the_outermost_repository_is_the_project]` `[Tested: test_a_home_folder_in_git_keeps_its_own_programs]` `[Tested: test_a_project_in_the_home_folder_itself]` `[Tested: test_python_and_the_plugin_agree_on_the_project]`
- **Ruled out:** Asking Git, because this decides which Git to start.
- **Limits & failure modes:** Someone who starts sk8r in their home folder, and reaches their tools through a link directly in it, such as a linked `~/bin`, has to start it somewhere else or put the real folder on `PATH`. When sk8r starts in a plain folder, everything below that folder counts as the project. Starting it in a folder that holds Git itself gives "Git isn't installed, or isn't on PATH outside this project".

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `find_program` | `suffixes` replaces `PATHEXT` on Windows; Git uses only `.exe` | Batch files read their arguments by other rules, and a commit message is an argument |
| Q2 | `find_program` | A program that can't be resolved is used when its folder is outside the project | Windows app aliases can be started but not resolved |
