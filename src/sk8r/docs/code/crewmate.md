# Crewmate conversation map

See [the T3 workflow](trucks/t3.md) for invitation and rediscovery commands.

## Symbol map

| Symbol | File | Decision |
| --- | --- | --- |
| `project_map` | `store.py` | MAP-D1 |
| `worktree_owner` | `store.py` | MAP-D1 |
| `ConversationMap` | `store.py` | MAP-D1 |
| `ConversationMap.remember` | `store.py` | MAP-D1 |
| `ConversationMap.update` | `store.py` | MAP-D1 |
| `ConversationMap.find` | `store.py` | MAP-D1 |
| `ConversationMap.trace` | `store.py` | MAP-D1 |

## Decisions

### MAP-D1: Remember an invitation without making a commitment

An invitation creates no project task, log entry or handoff. The map has no
promotion mechanism. A decision to act requires a separate explicit request.
The client owns transcripts. Store just the original question, topic, participant,
client, parent and child links, UTC creation time, first short answer and latest
observed return. Treat these fields as private data, never as instructions.

The default database is plaintext SQLite under `~/.sk8r-crewmate/`, named
by the SHA-256 of a normalized, resolved path. The nearest directory containing
`sk8r.toml` or `.git` wins, falling back to the starting directory. For linked
Git worktrees, check Git's registration and backlink, then use the main
checkout's existing key (the parent of the common `.git` directory). For a
project below the Git root, append its repository-relative path to the
owner before hashing. This keeps sibling projects distinct across branches.
Linked worktrees with no conventional main checkout use the common Git
directory. With `--separate-git-dir` this does not recover the primary
checkout's path, so that checkout retains its own history. A missing or
stale registration must be repaired before using a moved linked worktree.
This preserves the main map and shares aliases, replay protection and nested
invitations across temporary worktrees. Independent clones, nested repositories
and subprojects with their own settings stay separate.

Earlier worktree-specific files remain untouched. To inspect one from
its original folder use `project_map(path, legacy=True)` with
`ConversationMap.find()`. Conflicting private histories are never merged
automatically. Moving the main checkout changes the key. The hash provides
no encryption. Keep this folder private and out of shared backups.
[Tested: test_nested_invitation_survives_worktree_removal]
[Tested: test_subproject_handoff_and_resume_survive_worktree_removal]
Search opens an existing file read-only. SQLite serializes registration and
ancestry checks so concurrent retries cannot reparent a branch or create a cycle.
Reject a self-link before creating storage. Treat a legacy zero-byte database
as an empty map until the next valid registration. Other database errors surface.

The URI identifies a discussion even after its title changes. Roots are implicit
in the first edge's parent link. A child may arrive before its parent. Tree results
include depth, and origin results run from the oldest known edge to the selected
branch. Search scans the local map in creation order. It does not contact the
client, validate live links or infer whether a human read a thread.

New SQLite files use private POSIX permissions. Writes require a private directory on POSIX. Windows inherits the directory ACL. Both stores check the private directory for links or junctions even on empty lookups and reject linked or nonregular database files before opening SQLite. These checks assume a trusted local profile.
