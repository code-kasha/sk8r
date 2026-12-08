# Chat length warning

sk8r can remind you once per chat to wrap up and start a new one. When the warning appears, ask your AI to update
the project plan and briefing. Review them, then open a fresh chat in the same folder and ask “What's next?”

When a long chat fills its context window, the tool can compact it by summarizing earlier messages. Details can
drop out of that summary. Even before compaction, Liu et al. found that models often had more trouble using
information in the middle of a long input. Chroma found that performance across 18 models became less reliable as
inputs grew. [Claude Code on compaction](https://code.claude.com/docs/en/how-claude-code-works#when-context-fills-up)
· [Liu et al., TACL 2024](https://aclanthology.org/2024.tacl-1.9/)
· [Chroma, Context Rot, 2025](https://www.trychroma.com/research/context-rot)

## Turn it on or off

This is an early feature for Claude Code and Codex. The warning appeared in a Claude Code chat in T3 Code.
Codex emits the warning once the project and hook are trusted. T3 Code 0.1.14 does not display Codex hook
warnings yet.

Ask your AI to run the preview in your Git project. Review it before asking the AI to apply it. Use `codex` in
place of `claude` for Codex.

```text
sk8r context install claude --dry-run
sk8r context install claude --yes
```

Restart your chat app if it was open when you installed sk8r, so it can find `sk8r-context-hook` on PATH. Open a
new chat after adding the hook. Claude Code uses `.claude/settings.local.json`. Codex uses `.codex/hooks.json`.

### Approve the Codex hook

1. Open the project in the Codex CLI and approve the project trust prompt.
2. Run `/hooks`. Review and trust the `UserPromptSubmit` hook that runs `sk8r-context-hook codex` from
   `.codex/hooks.json`. Codex asks again if the definition changes. [Codex hook trust](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

To remove the warning, preview and apply the removal. Other settings and hook entries are preserved. If sk8r
finds an edited or duplicate copy of its hook, review the settings file before making further changes.

```text
sk8r context remove claude --dry-run
sk8r context remove claude --yes
```

## How sk8r estimates the warning point

The hook warns at 75% of the estimated compaction point. It uses the tool's setting or a recorded window with
a known rule first, then your [project override](hooks-reference.md#chat-length-settings), then the minimum of
at least three comparable recent local automatic compactions, then the bundled model estimate, then 100,000
tokens. The last completed turn supplies the token count, so an unusually large turn can reach compaction
before the warning appears. [Claude Code's auto-compact window](https://code.claude.com/docs/en/model-config#compaction-near-400k-on-a-1m-model)

These are tool and model observations checked on 2026-12-08. Window sizes and compaction points can vary with
settings, tool version and where the chat runs.

| Model | Tool and host | Compaction point and evidence |
| --- | --- | --- |
| `claude-opus-5-5` | Claude Code / T3 Code | **Observed** 365K–384K across 15 automatic events, median 368K |
| `claude-sonnet-5-5`, `claude-haiku-5-5` | Claude Code / T3 Code | **Unknown** for these sessions, with no automatic events recorded |
| `gpt-6.2-sol` | Codex / T3 Code | **Observed** once at 451,919 tokens. The 475K meter implies about 450K |
| `gpt-6.1-terra` | Codex / T3 Code | **Inferred** about 450K from the 475K meter |
| `gpt-6.2-astra` | Codex / T3 Code | **Inferred** about 245K from the 258.4K meter |
| `gemini-4-hydrogen` | Antigravity / T3 Code | **Unknown** with no window recorded |
| `grok-4.7` | Grok Build | **Documented** default of 85% of the window. The effective window here is **unknown** |
| `qwen3.5:9b`, `bonsai-2:27b` | Ollama | **Unknown** without checking the runtime window. Ollama trims overflow instead of compacting the chat |
| `qwen3.5-128k` | Ollama | **Observed** runtime window of 131,072 tokens with `num_ctx` configured |

[Codex 0.174.0 rule](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/protocol/src/openai_models.rs)
· [Grok Build sessions](https://docs.grok.com/build/features/sessions)
· [Ollama context length](https://docs.ollama.com/context-length)

## Send us your numbers

We can't test every model. Run the command below to see a sample of recent automatic compactions. The report
shows the tool, model, recorded tool versions, event count, minimum, median, maximum and checked date. It
excludes chat text, prompts, paths and session IDs. sk8r refreshes its private local estimates when you run
this command or install a hook. You decide whether to share the output.

```text
sk8r context observed
sk8r context observed --tool claude --json
```

Send numbers with the tool version, host and model in the
[Context limit report](https://github.com/code-kasha/sk8r/issues/new?template=context_limit_report.yml).
A vendor citation is also welcome. To update a bundled estimate, send a pull request to
[`src/sk8r/data/context-limits.toml`](../src/sk8r/data/context-limits.toml) with the supporting evidence.
