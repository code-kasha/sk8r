# Save a change and undo it safely

This guide covers saving changes, previewing undo, and checking recovery findings with `sk8r doctor`.
Undo restores files on disk. To remove a private file from earlier commits, see
[Clean up a private file you already committed](privacy.md#clean-up-a-private-file-you-already-committed).

If an undo entry lacks a required checksum, sk8r reports damaged history and skips that file,
including earlier changes to it. Other files can still be restored. If you save during a restore,
sk8r rechecks the file immediately before replacement and skips it if the contents have changed.

When sk8r replaces a file, it first saves a copy of the old contents and verifies the copy.
Just before replacement it checks whether the original changed. A newly created file has no earlier copy.

## Two people edit the itinerary

Suppose your assistant reads “Saturday” and prepares to change it to “Sunday”. While it works, you add
“Meet at the station” to the same file. If sk8r detects that edit, it stops the replacement.

1. Open the current itinerary and check that the meeting point is there.
2. Compare it with the proposed change. If sk8r reports a saved draft, use that copy.
3. Apply the day change to the current text. Check both the day and the meeting point.

If the backup could not be written or verified, the replacement stops. Check the reported location and
available space before retrying. Keep the original until you have verified the result.

## Undo a completed change

`sk8r undo preview` shows the latest change that can be taken back. `sk8r undo restore --yes` takes it back. Repeat to go
back one more step. With `--all`, both cover **every change since the first setup**, also the ones to your plan, log and
handoffs. sk8r keeps a copy of the text it removes, and tells you where.

If the latest change can't be taken back, for example because you edited the file since, or if part of the history is damaged, nothing is undone. The preview
then shows the next change and a digest. To take that one back, run `sk8r undo restore --yes --expect-digest DIGEST`.

Ask sk8r for an undo preview. With `--all`, it can include several changes across different files. Read every
path and the reasons for any skipped changes. If anything looks unexpected, decline. A preview
or a declined request leaves the files untouched.

| What happened since the save? | What to expect |
| --- | --- |
| The itinerary still contains exactly what sk8r saved. | The earlier version can be restored after approval. |
| Git only changed the file's line endings, as it often does on Windows. | Undo still works, because the text is the same. |
| sk8r created a new packing list and nobody changed it. | Undo can remove the new file, and keeps a copy. Check the preview before agreeing. |
| sk8r created the list, revised it and added another item. | `--all` can reverse all three changes, including creation. sk8r keeps a copy of the list and names it. |
| A backup fails verification. | The current file stays in place. Do not rely on the damaged copy to restore it. |
| You added a train time later. | sk8r leaves your edit in place and points you to the backup. Compare the copies yourself. |
| sk8r saved the itinerary twice before you added the train time. | The newer change blocks the older one too. Your train time stays in the file. |
| Another entry in the history is damaged. | sk8r reports the gap and reads the missing step from its second copy of the history. It can still undo changes supported by intact records. |
| A proposed replacement never happened. | There is no completed change to undo. |

For example, if the preview lists the itinerary and the packing list, undo can leave your train time
alone and still remove the unchanged packing list. Check the result for each file. Then read the
itinerary and the Pulse together. Restoring an older file does not decide which day you now want to travel.

The [undo module doc](../code/core/undo.md) shows how to preview a partial recovery in a temporary folder.

## If the file changed but undo recording failed

Read the error message before retrying. A failure during the undo preflight stops the write.
An error that says the file **was updated** means the change is already on disk. Repeating
an append in that case could add the same text twice.

1. Open the affected file and verify what landed. Keep a copy of the current file and any
   backup or recovery marker named in the error. An append backup may contain only the
   appended text.
2. Run `sk8r doctor` with the same project and state directory. If the primary record could
   not be saved, Doctor reports any unresolved marker as `undo.unresolved_recovery`. A marker
   blocks undo across the affected path. If sk8r could not save a marker, use the original
   error to identify the change.
3. Resolve the discrepancy using the current file, any verified backup, and the changes you
   intend to keep. Preview unresolved markers with `sk8r undo resolve --dry-run`, clear a
   verified marker with `sk8r undo resolve --id <record_id> --yes`, and
   review a fresh `sk8r undo preview` before restoring anything. To clear every marker you
   previewed, use `--all --yes --expect-digest <digest>` with the digest from the preview. If
   the markers have changed since, nothing is cleared. Don't edit markers with another program
   while this runs: it doesn't wait for sk8r, so a change made at that moment can be lost.
   A corrupt marker stays until you inspect and remove it yourself.

If the error says the primary history was recorded and only the backup history failed, the
primary record is already available for preview. Python callers can distinguish these cases
using `UndoError.details`. The CLI describes the outcome in the error message.

## If your project contains photos or documents

For a non-code project, the plan and records can live in Git while the actual files stay outside it.
Before AI edits or deletes those files, the design calls for a separate checkpoint folder with a list
of checksums. You can open the copies without sk8r. For moves or renames alone, a reversible list can suffice.
These checkpoints serve a different purpose from saving a chat's progress.
