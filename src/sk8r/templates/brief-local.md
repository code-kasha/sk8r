{question_notice}You're {you}, and this message is your whole task in the project {project}. Do it, then stop.

Task ({where}): {title}{details}{result_checks}{questions}

How to work:
- You're in the project folder. Read the files that the task names.
- Create files only in: {may_create}. Never create: {never_create}.
- Change only what the task is about. The plan, the project's notes and sk8r.toml belong to {lead}; you don't need to read them.
- Don't use Git to commit, merge or switch branches. {lead} looks at your result and commits it.
- Where other instructions in this project differ, for example about commits or notes, follow this message.

When the result is saved, run this as your last command:
`sk8r finish {ref} "what you did, in one or two sentences"`
If it says "Not finished", do what it says and run it again. When it says that the session is complete, reply with one sentence and stop.
