# Set up a code project

If you downloaded a website or an app and want to run it on your computer, sk8r can help your chat set it up.
First [install sk8r](start.md#install-sk8r) and open the folder that holds the code.

## Show the plan

Open your project folder in Codex or Claude Code. In T3 Code, use **Add Project → Local folder** and choose
**New thread**. Then send this message:

> Set this project up with sk8r. Follow `sk8r guide` and show me the whole plan before you start.

The chat looks for the kind of software in the folder. When sk8r recognises it, it can suggest a
[preset](presets.md) with commands that suit it. If the choice is unclear, ask which files point to that choice.

The plan shows what goes into `sk8r.toml`, which buttons you get, what the setup commands will install and which
local settings they can fill. The plan lists any commands that need your approval. If the project has a local web
address to check, it also shows where sk8r will wait for an answer.

In a terminal, `sk8r run --dry-run` shows the plan. In T3 Code, the chat can look up the project that should
get the buttons. To skip T3 registration, including `t3.json`, add `--t3 off` to the preview and the approved run.

## Say yes and see what worked

When the plan looks right, approve it. sk8r carries out the steps in order. Each program with a start check gets
its own result. When a check gets an HTTP answer, it reports the status and stops the program it started.
Ask your chat to tell you which steps passed and which ones still need attention.

To start the app for yourself, look for the project's run button in the T3 thread header, or open **Actions**.
If the run button has a dropdown, it is labelled **Script actions**.
If a button written to the settings file is missing, reload T3 Code with **Ctrl+R**. When sk8r wrote a `t3.json`
file instead, you can import its actions under **Settings → Projects → Actions** on versions of T3 Code that offer
that menu. [T3 Code's guide to project actions](https://github.com/pingdotgg/t3code/blob/main/docs/user/t3-json.md#project-actions-scripts)
describes the options.

Without T3 Code, `sk8r start --list` shows your run profiles. `sk8r start <profile>` starts the one you choose.

## If setup needs help

| What you see | What to do |
|---|---|
| No suitable preset | Preview a briefing with `sk8r pack init --dry-run`, or [set up a custom profile](#custom-profiles) to launch the app. |
| A setup command fails | Give the chat the failed command and its message. After you fix the cause, sk8r can reuse setup steps that already passed and are still current. |
| A setting is missing | Ask `sk8r doctor` what key is needed. Use the project's setup instructions to fill in the value on your computer. |
| The port is already in use | Ask the chat which address the plan is checking. Stop a program you own if you meant to close it, or choose another port in the project. |
| You want to reverse the setup | Run `sk8r undo --dry-run`, then `sk8r undo` after checking the list. It explains any changes it has to leave in place. |

If you also want the project to carry notes into the next chat, ask for a briefing and plan with `sk8r pack init`.
For the settings and command options, see [the run reference](run-reference.md).

### Custom profiles

Ask your chat to read the project's own setup instructions and define its launch commands in
`sk8r.toml`, using the `[run.dev]` section in the [run profile example](contributing-presets.md#the-file).
Ask for `sk8r config check` to validate the file, then `sk8r start PROFILE --dry-run` to review the
commands, with `PROFILE` replaced by the name your chat chose. Once the plan looks right,
`sk8r start PROFILE` launches it. To register T3 buttons, preview `sk8r run --dry-run` again.
