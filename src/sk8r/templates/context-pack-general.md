# Project context pack

The briefing a new session reads first, so it starts from what is already known instead of
searching again. A snapshot, not a history: the history is in the log.

## What this project is

What you are working on and what a good result looks like.

## Where things live

Each place this project uses outside this folder, with what it holds. For example:

- The application or game: its install folder.
- Saves, settings or data: their folders (Saved Games, AppData, Documents).
- Backups: where they are kept and the newest one known to be complete.

## Current state

Versions, the latest progress, what works and what does not. Keep it current; replace old
statements instead of adding to them.

## Rules for sessions

- Read this, the plan and the latest log entries first.
- Before changing anything outside this folder (settings, saves, installed files), make a
  backup of what is there now and check that it is complete. An incomplete backup is no backup.
  With the folders declared in `sk8r.toml`: `sk8r checkpoint save <label>`, then change nothing
  until `sk8r checkpoint guard` passes.
- Record what you did, decided or found as a dated log entry, with where the evidence is.
- Commit the briefing, plan and log at task boundaries; never commit the backups themselves.

## Next step

The next thing to do and how you will know it is done.

## Open questions

Decisions that need an answer.

## Trimming rules

Keep this file under 10 KB (10,000 bytes). Replace old statements; move history to the log
and link to it. Never discard handwritten material without keeping it elsewhere first. Edit
only outside the generated markers.

{start_marker}
{end_marker}
