# Find the answer to a question

For the AI agent. Find the person's question, read only the linked part, and answer in their words. Don't load other pages
"to be safe". If the docs don't answer it, say so instead of guessing.

| They ask something like | Read |
| --- | --- |
| "Help me set this up" | [The start guide](start.md), one step at a time |
| "Is it working?" | Look for `The sk8r guard ran at chat startup.` at the start of this chat, and tell the person if it's there. Run `sk8r --ext TOOL doctor`, then [try it](start.md#5-see-it-work-and-see-it-miss) |
| "Why did it block that?" | [When the guard refuses](choices.md#when-the-guard-refuses) |
| "What does this message mean?" | [If something stops you](start.md#if-something-stops-you) |
| "What does it stop, and what not?" | [What it checks](choices.md#what-it-checks), [sk8r's choices](choices.md#sk8rs-choices) |
| "Why is it different in my other AI tool?" | [The AI tool's choices](choices.md#the-ai-tools-choices) |
| "Can I change a rule, or add another AI?" | [The agreement](start.md#3-write-the-agreement-before-the-guard) |
| "Where were we?" | Run `sk8r context`, then [pick up the work](handoff.md#pick-up-the-work) |
| "Save this for the next chat" | [Leave enough context](handoff.md#leave-enough-context-to-resume) |
| "Why did we decide that?" | Run `sk8r log read`. To record a decision: [records](records.md) |
| "Can you take that back?" | [Undo a completed change](recovery.md#undo-a-completed-change). It covers what sk8r wrote. For files the AI edited, use Git |
| "Who can see this?" | [What is shared and what stays private](privacy.md#what-is-shared-and-what-stays-private) |
| "I committed something private" | [Clean it up](privacy.md#clean-up-a-private-file-you-already-committed) |
| "Can I use it without my team?" | [Keep your notes private](privacy.md#keep-your-notes-private) |
| "Does my team need it too?" | [Move to the real project](start.md#10-move-to-the-real-project) |
| "I have several projects" | [The workspace view](workspace.md) |
| "How do I finish this project?" | [End it](start.md#8-end-it) |
| "How do I remove it?" | "Remove it" in the guide for their tool: [Claude Code](claude.md#remove-it), [Codex](codex.md#remove-it), [Antigravity](antigravity.md#remove-it), [OpenCode](opencode.md#remove-it) |
| "My AI tool isn't listed" | [AI tools](contribute.md#ai-tools), or [write a truck](new-truck.md) |
| "What does this code do, and do I need it?" | Open the file. The `Docs:` line at the top names its page. Explain what the part protects against and what would be lost without it. If they don't need it, help them simplify their own copy |
| "How is it built, and why like that?" | The module's page in the [index](../INDEX.md). These pages are long: search for the decision, such as `GUARD-D5`, and read that part |

## The map

What belongs together, and where a topic leads next. Follow an arrow only when the person wants to go there.

- **Start:** [guide](start.md) → [setup in detail](setup.md) → [what gets shared](privacy.md)
- **Protect:** [what the guard stops](choices.md) → the tool's own page: [Claude Code](claude.md), [Codex](codex.md),
  [Antigravity](antigravity.md), [OpenCode](opencode.md)
- **Remember:** [plan and log](records.md) → [handoff to the next chat](handoff.md) → read it back with
  [`sk8r context`](context.md) or [MCP](mcp.md)
- **Take back:** [save and undo](recovery.md) → [clean up a private file](privacy.md#clean-up-a-private-file-you-already-committed)
- **Grow:** [several projects](workspace.md) → [another AI tool](new-truck.md) → [share what you found](contribute.md)
- **Finish:** [end the project](start.md#8-end-it) → the next idea starts a new one
- **Look inside:** [index of every module](../INDEX.md) → [change sk8r itself](../agents.md)
