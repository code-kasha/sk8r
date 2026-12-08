# Using sk8r in work and client repos

Check the team's rules on AI, client data and repository changes before setup. If the team allows AI on the work
but hasn't agreed to share sk8r's files, keep them local to your clone. Use only tools the team has approved for
the data they will read.

## Keep it local

Give your AI this rule in the chat, and repeat it when you start a new one.

> Keep sk8r local until the team agrees. Never stage, commit or merge sk8r's files. Never edit an existing
> `AGENTS.md` or `CLAUDE.md` for sk8r. Use `.git/info/exclude` for new local files. Leave `.gitignore` alone.

For the briefing and plan, start with `sk8r pack init --dry-run`. Review every path before you let anything write.
Setup can add blocks to existing AI instructions. If the preview would change a shared file or an existing
`AGENTS.md` or `CLAUDE.md`, stop there. You can keep a separate plan, briefing and log by hand and tell each new
chat which files to read. If a name is already taken, pick an unused path for your own notes. Leave shared files
to the team's normal workflow.

From the repo root, `git rev-parse --git-path info/exclude` prints the path to the local exclude file. In a plain
clone it is `.git/info/exclude`. Add an entry for each new local path your setup will use. Keep the existing
entries. Leave `.gitignore` alone because it is itself a change to the repo.

| Example exclude entries | When they apply |
|---|---|
| `/sk8r.toml`, `/TODO.md`, `/docs/context-pack.md` | Settings, plan and briefing from pack setup. Use the actual paths in the preview if they differ. |
| `/AGENTS.md`, `/CLAUDE.md` | AI instructions created for this setup, only when the files are new. |
| `/log.md` | Your own work log. sk8r creates this by default for an everyday project. |
| `/t3.json` | Optional T3 action file from run setup. Check the preview for project environment files too, such as `.env`. |
| `/.claude/settings.json` | Optional Claude commit reminder. |
| `/.claude/settings.local.json`, `/.codex/hooks.json` | Optional chat length warning for Claude Code or Codex. Codex's project hook file shows in `git status` unless it is excluded or already ignored. |
| `/.team/questions/`, `/.team/logs/` | Questions and results from local models if you use those features. If the team already uses these folders, list only your new files. |

The setup preview tells you what it plans to write. Exclude rules apply to untracked files. They can't hide an
edit to a tracked file. If a hook settings file is already tracked, leave it alone for local use. The optional Git
pre-commit hook normally lives at `.git/hooks/pre-commit`, and sk8r's private setup records normally live under
`.git/sk8r/`. Those paths are already inside Git's own directory. Skip hooks for a local trial if your team hasn't
approved them.

Run `git status` before every push. Check that no local sk8r files are staged. Also review the commits you're about
to push. A clean working tree can still have a local-only file in a commit, and exclude rules can't remove it.

## What works with local files?

You can update the plan, briefing and log in the working folder and use them to pick up in a new chat. Ask
“What's next?” and give the chat the paths if the repo's instructions don't name them. With local settings and a
repo that already has a commit, `sk8r pack` refreshes the briefing from the working-tree plan when you're on the
configured records branch. `sk8r status` can read the local plan there too.

When you run `sk8r status` from another branch, it reads the settings and plan committed on the records branch
(often `main`). Branch handoffs with `sk8r brief` also need those committed files and task claims. `sk8r step check`
uses the committed records and checks the step's commits against its base. Use a written handoff for local notes.

## If the team agrees to share it

sk8r runs locally and does not send the briefing or log anywhere. Your AI tool may send the files it reads to
its provider. The briefing and log describe the work in plain language. Treat them as internal docs and keep
them out of public repositories.

sk8r's own project keeps its records on `main` and has one lead edit them. Your team can choose its records
branch in `sk8r.toml` with `project.records_branch` and decide who edits the records. In a pull-request workflow,
review records changes in a PR and land them on that branch before a builder uses the committed claim. Code can
still go through your normal feature branches and PR reviews.

Once the team agrees, review the files together. Remove the local exclude entries for the files you agreed to
share, stage those paths by name and commit them through the team's normal process. Keep personal settings and
internal notes local unless the team has approved sharing them too.
