# Word list

| Word | What it means here |
|---|---|
| **Project** | A folder where you and your chats keep the files for one piece of work. |
| **Thread** | One conversation in T3 Code. A new thread has its own conversation history. It can still read the project's files. |
| **Model** | The AI you choose for a chat. A **local model** runs on your computer. |
| **Master** | The model you choose to look after the plan and review other models' work. The settings call it the **lead**. You decide what to accept. |
| **Briefing** or **pack** | A short file with what the project is, where things stand and what comes next. Your chat writes the notes. `sk8r pack` updates the marked part with progress from the plan. |
| **Plan** | The list of tasks, usually in `TODO.md`. A plan can span several files. Ask your AI to tick a task when you accept the work. |
| **Pulse** | The generated section near the top of the plan with current work, Next and one-offs. [Read about the Pulse](pulse.md). |
| **beat** | The context for your work that stays with the plan as you switch chats or models. |
| **Revive** | Refresh the Pulse's in-progress list from the plan and Git after it skips a beat. |
| **Pulse check** | The check `sk8r step new` runs before starting a claimed task. |
| **Jack in** | Give a fresh chat the Pulse through the chat-start hook. |
| **Flatlined** | The Pulse needs repair because it names finished work, has a ticked one-off still listed, or is missing its section or Next line. |
| **Log** | Dated notes about what happened or what you decided. In an everyday project the main log is `log.md`. Each local model can also have its own work log. |
| **Git** | A program that keeps a history of versions of files. A project folder with a Git history is a **repository**. |
| **`git init`** | Starts a Git repository in the current folder. It creates the hidden `.git` folder where Git keeps its records. |
| **Commit** | A saved version of selected files with a short message about what changed. You can make a commit on your computer without uploading it. |
| **Stage** | Choose the changes that will go into the next commit. |
| **Branch** | A line of work in Git. People often keep the plan on a branch called `main` and use other branches for separate tasks. |
| **Phase** | A group of related tasks in the plan. A **phase branch** gathers their changes. A **step branch** holds the changes for one task. |
| **Claim** | A saved assignment in the plan. It names the model responsible for the task and can name its branch. |
| **Merge** | Bring changes from one Git branch into another. A merge commit can record where the two lines of work came together. |
| **Worktree** | A working copy of a Git repository. Git can give another branch its own folder so two branches can be open at once. |
| **Records branch** | The branch sk8r reads for the project's committed plan and team settings when you work on another branch. |
| **Check** | A rule for a local model's result, such as the headings a table needs. It is written under the task as a `check:` line. |
| **Job** | One committed version of a local model's task. A change to the title, model, notes or allowed paths starts a new job. |
| **Checkpoint** | A verified copy of files in folders your project uses outside its own folder, such as a manuscript or an app's settings. |
| **Checksum** | A short value calculated from a file's contents. sk8r uses SHA-256 checksums to tell if copied files match the originals. |
| **Hard link** | Another name for the same file. Editing the file through either name changes the same data. |
| **Symbolic link or Windows junction** | A file or folder entry that points somewhere else. A junction points to a folder on Windows. |
| **uv** | The tool you use to install and update sk8r. It can also install what a Python project needs. |
| **Terminal** | An app where you type commands. Windows users can open Terminal or PowerShell. |
| **PATH** | The list of places where your computer looks for commands such as `sk8r`. |
| **Exit code** | The number a command returns when it stops. In sk8r, `0` usually means success and other numbers explain why it stopped. |
| **JSON** | A text format for data that programs and AI tools can read. `--json` asks sk8r for this format when the command offers it. |
| **UTF-8** | A way to save text that supports many languages. Choose it when an editor asks how to save a sk8r text file. |
| **WSL** | Windows Subsystem for Linux, which lets you run Linux on a Windows computer. |
| **Preset** | A ready-made set of commands and settings for software sk8r recognises. |
| **Run profile** | The set of commands for one way to start a project, such as running the whole app during development. |
| **`.env` file** | A file of settings the app can read on your machine. It can hold passwords and other values that belong on your computer. |
| **Dry run** | A preview of what a command would do. It leaves the project as it is. |
| **Hook** | A command Git or your chat app calls automatically. sk8r has hooks for commits, long chats and fresh chats. |

To set up a project, go to [Start here](start.md). To look up a command, see [All commands](README.md#all-commands).
