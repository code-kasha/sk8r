# Core Connection (`sk8r.core.connection`)

## Summary

Explicit extension registry connecting commands, settings, messages, checks, setup steps, lifecycle moments, and guide topics with pre-validation and runtime failure isolation.

**Layout:** Package (`connection/`) split into three one-screen files — data shapes (`models.py`), runtime boundary validation (`validate.py`), and registry/dispatch (`registry.py`).

## Minimal runnable example

```python
from sk8r.core.connection import CommandSpec, CoreConnection, Extension


def pending(lines):
    return [line[6:] for line in lines if line.startswith("- [ ] ")]


connection = CoreConnection()
checklist = Extension(
    name="trip-checklist",
    commands=(CommandSpec(name="pending", summary="List open tasks", handler=pending),),
)
if not connection.register(checklist):
    raise RuntimeError(connection.failure_messages())

tasks = ["- [x] Choose the day", "- [ ] Check Sunday trains"]
assert connection.run_command("pending", tasks) == ["Check Sunday trains"]
print(connection.run_command("pending", tasks))
```

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `EXTENSION_API_VERSION` | `models.py` | CONN-D1 |
| `VALID_MOMENTS` | `models.py` | CONN-D1 |
| `MomentDecision` | `models.py` | CONN-D1 |
| `CommandSpec` | `models.py` | CONN-D1 |
| `CheckSpec` | `models.py` | CONN-D1 |
| `MomentSpec` | `models.py` | CONN-D1 |
| `GuideTopic` | `models.py` | CONN-D1 |
| `Extension` | `models.py` | CONN-D1 |
| `ExtensionFailure` | `models.py` | CONN-D1 |
| `validate_extension` | `validate.py` | CONN-D1, Q1 |
| `CoreConnection` | `registry.py` | CONN-D1 |
| `CoreConnection.register` | `registry.py` | CONN-D1, Q1 |
| `CoreConnection.load_factory` | `registry.py` | CONN-D1 |
| `CoreConnection.dispatch_moment` | `registry.py` | CONN-D1, Q2 |
| `CoreConnection.dispatch_before_action` | `registry.py` | CONN-D1, Q2 |
| `CoreConnection.run_command` | `registry.py` | CONN-D1, Q2 |
| `CoreConnection.extensions` | `registry.py` | CONN-D1 |
| `CoreConnection.commands` | `registry.py` | CONN-D1 |
| `CoreConnection.checks` | `registry.py` | CONN-D1 |
| `CoreConnection.setup_steps` | `registry.py` | CONN-D1 |
| `CoreConnection.guide_topics` | `registry.py` | CONN-D1 |
| `CoreConnection.failures` | `registry.py` | CONN-D1 |
| `CoreConnection.failure_messages` | `registry.py` | CONN-D1 |

## Conscious decisions

### CONN-D1: Explicit, pre-validated extension registration and runtime failure isolation

- **Where:** `models.py`, `validate.py`, `registry.py`.
- **Problem:** Packages and client trucks need a structured way to add commands, settings, messages, checks, setup steps, lifecycle hooks, and guide topics without letting a broken extension partially register half its contributions or crash the core.
- **Chosen design:**
  - Extensions are explicit immutable `Extension` objects registered via `CoreConnection.register()` or `load_factory(name, factory)`.
  - Extensions declare `api_version = EXTENSION_API_VERSION` (currently `1`); `validate_extension()` rejects unsupported versions and validates all seven surfaces before `register()` mutates any registry, then re-wraps every spec with `owner=ext.name`.
  - `dispatch_before_action()` implements a fail-closed contract (`MomentDecision`): any handler exception, `False`, `{"allowed": False}`, or `MomentDecision(allowed=False)` blocks the action. `[Intent]` `[Tested: test_extension_api_version_and_fail_closed_before_action]`
  - Failures during `load_factory()`, `register()`, `dispatch_moment()`, `dispatch_before_action()`, or wired `SetupEngine` step planning are recorded as `ExtensionFailure(name, stage, reason)` and formatted via `failure_messages()` (`core.23a`). `[Intent]` `[Tested: test_all_seven_extension_points_and_broken_extension_isolation]` `[Tested: test_all_seven_core_parts_work_together_in_isolated_worktree]`
- **Ruled out:** Implicit plugin auto-discovery at import time, or mutating registries eagerly before validation completes.
- **Limits & failure modes:** Pre-validation is not transactional against downstream exceptions; `dispatch_moment()` shallow-copies `payload` and `run_command()` lets command handler exceptions propagate. `[Tested: test_external_adapter_fixture_contract]`

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `validate_extension` | Accepts `object` and narrows with `isinstance` across all seven surfaces before `register()` mutates any state or re-wraps `owner=ext.name` | Prevents partial registration and owner spoofing while keeping Pylance/Pyright free of unreachable-code warnings |
| Q2 | `CoreConnection.dispatch_moment` | Passes a fresh shallow `dict(data)` copy per handler and records handler exceptions in `_failures`, whereas `run_command()` lets handler exceptions propagate | Isolates passive lifecycle hooks from one another while letting direct command invocations report failures to their caller |
