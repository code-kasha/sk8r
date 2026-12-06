# Result: a modded Cyberpunk 2077, checkpointed and switched

**Dates:** 2026-12-02 and 2026-12-03 · **Platform:** Windows 11 · **Agents:** `gpt-6.2-sol` ran the
trial, `claude-opus-5-5` checked it · **sk8r build:** the unreleased general-projects branch
(`9a4ce05` for the checkpoint, `eb42c4a` for the switch).

**Outcome: success, with one design change.** sk8r checkpointed a heavily modded game setup, switched
its saves to an older state and back without changing a byte, and prepared a shareable mod list. The
trial also showed that switching can break a mod manager's hard links. sk8r now refuses that by default.

## The project

A notes repository for one game: patch 2.5, 112 enabled mods deployed by Vortex and 27 save slots.
Nothing in it is code. The files that matter live in five other places on two drives.

## What happened

| Step | Result |
|---|---|
| Light setup (`sk8r pack init --general`) | Briefing, plan and log beside the project's own files |
| Declare the folders | Saves, game settings, mod manager data, staging folder and deployed mod files; all private, without the game install |
| `sk8r checkpoint save` | 6,242 files, 1.48 GB, in five folders; every checksum verified |
| `sk8r checkpoint guard` | Protected and current |
| Rehearsal | The switch tried first on isolated copies of both states |
| `sk8r checkpoint switch`, saves only | 12 files replaced and 9 removed, after an automatic, verified safety checkpoint |
| Switch back | All 84 save files had their original paths and SHA-256 checksums |
| Independent check | A second agent compared the live saves with both checkpoints: identical |
| In the game | The owner confirmed that the saves load properly |
| `sk8r share` | A local list of 112 mods with versions and source links |

The owner approved the live switch and published the mod collection themselves, in their own tools.

## What did not go well

1. **Hard links.** Vortex gives each deployed file two names: one in its staging folder, one in the
   game. The trial found 2,525 such files. In a reproduction, a switch and back restored the contents
   of both names but left them as separate files, which a checksum cannot show. The live trial was
   limited to saves. **Changed in sk8r:** `switch` refuses to replace or remove hard-linked files
   unless you pass `--allow-hard-links`.
2. **A running mod manager makes the checkpoint stale.** Opening Vortex after the trial rewrote its
   database and logs, and `guard` then reported `changed since`. That is correct, but a new full
   checkpoint took about 20 minutes. Close such programs before saving.
3. **A scare that was not sk8r's.** After the trial the game's screen strobed. The save files matched
   their checksums, which pointed away from the switch. The strobing stopped when the owner turned off
   a fatigue mod.

## Limits

- Windows only, one machine, one game. The live switch covered saves, not settings or mods.
- No full recovery of the mod setup has been tried.
- The hard-link refusal is tested in temporary folders, not on the live mod folders.
