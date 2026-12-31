# Write a truck for another AI tool

A truck connects one AI tool to sk8r. You describe how your tool talks. sk8r brings the checks, setup and Doctor.

**The names on this page may still change in a later release.** The release notes will say so.

## Before you start

Your tool needs a way to run a program before it edits a file, usually called a hook. Find these answers in its documentation, and try them:

1. What does the hook get as input? Look for the tool's name, the file path, the working folder and the model.
2. What does it have to answer to block an edit?
3. What happens if the hook fails or can't start? Some tools block, others let the edit through.
4. Where does the project keep its hook settings?

## Pick your classes

| Start from | When |
| --- | --- |
| `StandardTruck` | Your tool has hooks for edits, commands and the start of a chat. Most trucks start here |
| `BaseTruck` and some interfaces | Your tool can't do all of that |

| Interface | You fill in | You get |
| --- | --- | --- |
| `EditGuard` | `edit_tools`, `edited_files()`, `model_names()` | Checks on file edits |
| `CommandGuard` | `command_tools`, `command_text()` | Checks on delete and move commands |
| `RuleWatch` | `add_note()` | A notice when a command changes the project's rules |
| `SessionNotes` | `add_note()` | A note in every new chat that the guard ran, with the Pulse and open handoffs |
| `ProjectFiles` | `files` | Setup, updates, repair and Doctor |

For example, `class MyTruck(EditGuard, ProjectFiles)` only checks edits. That's allowed. Setup, Doctor and the guide then say what it doesn't check.

## A complete example

This truck is for an invented tool called Example. Your editor marks what is still missing, and Python names all of it when you run the truck.

```python
from pathlib import Path

from sk8r.trucks import Event, HookFile, Moment, Reply, SkillFile, StandardTruck, find_moment

HOOKS = b'{"before_tool": "sk8r-example-hook"}\n'
SKILL = b"Start with `sk8r context`. If the guard denies an edit, stop and ask.\n"
MOMENTS = {
    "before_tool": Moment.BEFORE_TOOL,
    "after_tool": Moment.AFTER_TOOL,
    "chat_start": Moment.CHAT_START,
}


class ExampleTruck(StandardTruck):
    name = "example"
    title = "Example"
    blocks_without_hook = False
    edit_tools = ("write", "edit")
    command_tools = ("terminal",)
    files = (
        HookFile(".example/hooks.json", HOOKS),
        SkillFile(".example/skills/sk8r.md", SKILL),
    )

    def read_event(self, payload):
        return Event(
            find_moment(MOMENTS, payload["event"]),
            payload,
            tool=payload.get("tool", ""),
            folder=payload["folder"],
            cwd=Path(payload["folder"]),
        )

    def edited_files(self, event):
        return (event.payload["path"],)

    def model_names(self, event):
        return (event.payload["model"],)

    def command_text(self, event):
        return event.payload["command"]

    def allow(self, event):
        return Reply({"answer": "allow"})

    def deny(self, event, reason):
        return Reply({"answer": "deny", "reason": reason})

    def add_note(self, event, note):
        return Reply({"note": note})


main = ExampleTruck().main
extension = ExampleTruck().extension
```

Then name both in your package's `pyproject.toml`, here for a file called `example_truck.py`:

```toml
[project.scripts]
sk8r-example-hook = "example_truck:main"

[project.entry-points."sk8r.extensions"]
example = "example_truck:extension"
```

Install the package next to sk8r. After that, `sk8r --ext example setup plan --mode project` and `sk8r --ext example doctor` work.

## Adapt it to your tool

| Your tool… | Do this |
| --- | --- |
| lets edits through when the hook fails | Replace `failed()`, so it answers with a denial instead of exit code 2 |
| calls the hook for every tool, not only edits | Set `sees_every_tool = True` |
| sends paths that start from the working folder | Set `accepts_relative_paths = True` |
| edits its own notes outside the project | Set `stays_in_project = False` |
| keeps hooks in a settings file that belongs to the person | Use a `SettingsFile` with a merge, so their settings stay |
| can switch hooks off in its settings | Report it from `find_problem()` |
| needs a step that sk8r can't see, such as trust | Mention it in `doctor_notes()` |
| picks the model itself | Return True from `is_auto_model()`, and let the person decide in `ask()` |

**Easy mistakes**

- **One item needs a comma:** `("write",)` is a list with one item, and `("write")` is only text. sk8r blocks or refuses the second one.
- If your tool lets edits through on an error code, implement `failed()` to return a denial using `self.failure_reason()` and leave `exit_code` at 0. Keep raw exception text out of the reply.
- **`sees_every_tool = True` skips tools you didn't list:** a new or renamed edit tool goes unchecked until you add it to `edit_tools`. Set `edits_files` on the `Event` if the tool tells you that a call edits files.
- **`stays_in_project = False` skips files outside every sk8r project:** your tool's own permissions decide there. All four trucks work this way. Check first that your tool really asks the person there.
- **Files with hard links are refused** in every truck.

**Want a stricter rule?** Return `None` from `also_refuse()` when your truck has no
objection. Any string blocks the action. By default sk8r shows catalogue wording
for both `also_refuse()` and `Blocked` and hides a truck-supplied target.
To show your own text, set `allow_custom_refusal_text = True` on the concrete
truck class. Subclasses must opt in again. This also enables display of the
optional verified project-relative target in `Blocked.details`. Control filtering
cannot remove ordinary private text. Use a short fixed reason without secrets or
raw payloads. If only whitespace or control characters remain, or the string
is empty, sk8r shows the default `guard.denied` explanation.

```python
def also_refuse(self, event):
    return "Ask before changing the database." if "migrations/" in str(event.payload) else None
```

You can't replace the check itself. Python refuses a class that tries, which prevents accidents. It can't stop code that changes sk8r's classes on purpose.

## Upgrade an existing truck

Run `sk8r --ext example doctor` with your truck's extension name. If Doctor
mentions `missing_model`, `failure_note` or `unsafe_target`, the truck still loads. sk8r ignores
these templates because they can expose private details from exceptions.
Remove the attributes from the truck or the mixin that defines them.

| Old customization | How to migrate |
| --- | --- |
| `missing_model` | Remove the hint. Guard uses fixed catalogue guidance for missing model identity. |
| `failure_note` | Use the default failure message. If your tool needs a custom `failed()` reply, use `self.failure_reason()` for its text. |
| `unsafe_target` | Use the shared path checks. For a tool-specific problem, import `Blocked` from `sk8r.trucks` and raise `Blocked("Cannot verify this file.", message_id="guard.unsafe_target")`. |
| `return ""` in `also_refuse()` | Use `return None` wherever you meant to leave the decision to the shared checks. |

If your own methods format these templates, update those methods too. Run
Doctor again and check that the migration notes have disappeared.

## Test it before you trust it

- `sk8r-example-hook --check` prints `ok`.
- In a practice project, ask your AI to change `sk8r.toml`. It has to be denied.
- Ask for an ordinary edit. It has to go through, and your tool's own permission questions still have to appear.
- Move a file onto a protected one, edit a file with accents in its name, and send an edit without a model. The first and the last have to be denied, and the accents have to come through correctly.
- Make the hook fail, for example with a broken input. The edit has to be blocked.
- For a truck inside sk8r itself, add it to the lists in `tests/test_truck_standard.py` and its files to `GUARD_FILES`. That is required. It then gets the same tests as the others, and the other trucks protect its files too.

**Working with an AI?** Give it this page, your tool's hook documentation, and the truck in `sk8r/trucks/` that is most like your tool. Test the result yourself.

## Functions or classes?

**Start with the problem, then pick the tool that fits it.** sk8r uses both:

- **The core uses functions.** A path goes in, an answer comes out. There is nothing to inherit, and it's easy to test.
- **Trucks use classes.** They are many things of the same kind. Most of it is shared, and each has its own accent.

See the [truck blueprint reference](../code/trucks/shared.md) for the design decisions.
