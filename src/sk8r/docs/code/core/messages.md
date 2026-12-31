# Core Messages (`sk8r.core.messages`)

## Summary

Owned, user-overridable message catalogue loaded from `messages.toml` that keeps personal UI wording separate from canonical log wording.

**Layout:** Single module (`messages.py`) backed by package data (`messages.toml`).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `MessageCatalogue` | `messages.py` | MSG-D1 |
| `MessageCatalogue.register` | `messages.py` | MSG-D1, Q1 |
| `MessageCatalogue.apply_user_overrides` | `messages.py` | MSG-D1 |
| `MessageCatalogue.known_ids` | `messages.py` | MSG-D1 |
| `MessageCatalogue.has` | `messages.py` | MSG-D1 |
| `MessageCatalogue.clone` | `messages.py` | MSG-D1 |
| `MessageCatalogue.render` | `messages.py` | MSG-D1, Q2 |
| `MessageCatalogue.render_for_log` | `messages.py` | MSG-D1 |

## Conscious decisions

### MSG-D1: Single-owner message catalogue separating user display overrides from canonical logs

- **Where:** `messages.py` (`MessageCatalogue`), `messages.toml`.
- **Problem:** Users should be able to customize personal UI wording without letting one extension overwrite another's message IDs, without letting broken user format placeholders crash rendering, and without mutating the canonical wording recorded in shared logs.
- **Chosen design:** Load core templates from `messages.toml` under `owner="core"`. `register()` rejects empty IDs, non-string templates, and cross-owner collisions (`existing_owner != owner`), while permitting the same owner to re-register its own ID. `render()` uses `self._overrides.get(msg_id, default)` and falls back to the default template on `(KeyError, ValueError, IndexError)`. `render_for_log()` always formats `self._defaults[msg_id]`, bypassing user overrides completely. `[Intent]` `[Tested: test_project_overrides_user_defaults_but_cannot_loosen_safety_or_messages]` `[Tested: test_log_tail_is_bounded_and_append_scales_linearly]`
- **Ruled out:** Inline Python dicts scattered across modules, or applying user overrides to shared log entries.
- **Limits & failure modes:** `apply_user_overrides()` replaces the override dict wholesale without validating IDs itself (validation happens in `SettingsStore`), and `render()` does not catch `TypeError` in user format specs. `[Untested]`

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `MessageCatalogue.register` | Permits the same `owner` to overwrite its own `msg_id` while rejecting a different `owner` | Supports idempotent re-registration by an owner while blocking accidental or hostile cross-extension overrides |
| Q2 | `MessageCatalogue.render` | Catches `(KeyError, ValueError, IndexError, AttributeError)` on a user override and falls back to `self._defaults[msg_id]` | Keeps malformed personal message templates in user config from breaking runtime output |

## Guard identifiers

The catalogue includes client-independent canonical summaries for all [guard identifiers](../trucks/shared.md#truck-d14-explain-a-refusal-inside-the-clients-reason-field).
The shared truck renderer reads these canonical defaults without user overrides and attaches bounded recovery
and agent instructions separately. `SettingsStore` rejects `guard.*` keys in user `[messages]` overrides so
personal wording settings cannot alter the identifier, the decision, or the instructions supplied to an agent.
