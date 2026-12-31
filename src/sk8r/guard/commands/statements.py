"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6, GPT-6.3 Astra, GPT-6.2 Sol, DeepSeek V4.1 Flash
Date: 2026-12-31
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sk8r.guard.commands.expand import find_matching_paren
from sk8r.guard.commands.tokens import UNKNOWN, Token, tokenize

_BASH_SEPS = frozenset({";", "\n", "&&", "||", "|", "|&", "&", "{", "}", "(", ")", ";;", ";&", ";;&"})
_PS_SEPS = frozenset({";", "\n", "&&", "||", "|", "&", "{", "}"})
_CMD_SEPS = frozenset({"\n", "&&", "||", "|", "&", "(", ")"})
_CMD_DUP_REDIR_RE = re.compile(r"&[0-9]$")
_BASH_PREFIXES = frozenset({
    "if", "elif", "while", "until", "then", "else", "do", "done",
    "fi", "!", "coproc", "esac", "function",
})
_PS_PREFIXES = frozenset({"else", "try", "catch", "finally", "function", "filter"})
_PS_CONDS = frozenset({"if", "elseif", "while", "switch", "foreach"})


@dataclass(frozen=True)
class Statement:
    kind: str
    tokens: list[Token]
    sep: str = ""
    had_prefix: bool = False
    negated: bool = False


def unwrap_ps_group(rhs: list[Token]) -> list[Token] | None:
    is_group = (
        len(rhs) >= 2 and rhs[0].operator and rhs[-1].operator
        and rhs[0].text in ("(", "@(") and rhs[-1].text == ")"
    )
    return rhs[1:-1] if is_group else None


def single_nested_parts(val: str, nested: tuple[str, ...]) -> list[str]:
    if val != UNKNOWN or len(nested) != 1:
        return []
    return [t.text for t in tokenize(nested[0], powershell=False) if not t.operator]


def _reorder_redirects(stmt: list[Token]) -> list[Token]:
    words: list[Token] = []
    redirs: list[Token] = []
    idx = 0
    while idx < len(stmt):
        tok = stmt[idx]
        if tok.operator:
            redirs.append(tok)
            idx += 1
            takes_target = tok.text not in ("<<", "<<-") and not _CMD_DUP_REDIR_RE.search(tok.text)
            if takes_target and idx < len(stmt) and not stmt[idx].operator:
                redirs.append(stmt[idx])
                idx += 1
        else:
            words.append(tok)
            idx += 1
    return words + redirs


def iter_statements(tokens: list[Token], *, powershell: bool, cmd_mode: bool = False) -> list[Statement]:
    seps = _CMD_SEPS if cmd_mode else (_PS_SEPS if powershell else _BASH_SEPS)
    prefixes = () if cmd_mode else (_PS_PREFIXES if powershell else _BASH_PREFIXES)
    keep_redirs = cmd_mode or not powershell
    items: list[Statement] = []
    idx = 0
    while idx < len(tokens):
        if tokens[idx].operator and (not keep_redirs or tokens[idx].text in seps):
            op = tokens[idx].text
            if not powershell and op == "(":
                end = find_matching_paren(tokens, idx)
                items.append(Statement("subshell", tokens[idx + 1 : end]))
                idx = end + 1
            else:
                items.append(Statement("op", [], sep=op))
                idx += 1
            continue
        had_prefix = negated = False
        while idx < len(tokens) and not tokens[idx].operator:
            kw = tokens[idx].text.lower() if powershell else tokens[idx].text
            if kw not in prefixes:
                break
            had_prefix, negated = True, negated or kw == "!"
            idx += 2 if kw in ("function", "filter") else 1
        if idx >= len(tokens) or (tokens[idx].operator and (not keep_redirs or tokens[idx].text in seps)):
            if had_prefix:
                items.append(Statement("op", [], had_prefix=True))
            continue
        head = tokens[idx].text.lower() if powershell else tokens[idx].text
        if (
            powershell and not cmd_mode and head in _PS_CONDS and idx + 1 < len(tokens)
            and tokens[idx + 1].operator and tokens[idx + 1].text == "("
        ):
            end = find_matching_paren(tokens, idx + 1)
            inner = tokens[idx + 2 : end]
            if (
                head in ("if", "elseif") and not tokens[idx].quoted
                and len(inner) == 1 and inner[0].ps_status
                and end + 1 < len(tokens) and tokens[end + 1].operator and tokens[end + 1].text == "{"
            ):
                items.append(Statement("ps_cond", [], had_prefix=True))
            elif head == "foreach":
                in_idx = next(
                    (i for i, t in enumerate(inner) if not t.operator and t.text.lower() == "in"), -1
                )
                body = ([inner[0]] if inner else []) + (inner[in_idx + 1 :] if in_idx >= 0 else [])
                items.append(Statement("ps_foreach", body, had_prefix=True))
            else:
                items.append(Statement("ps_cond", inner, had_prefix=True))
            idx = end + 1
            continue
        stmt, paren_depth = [], 0
        while idx < len(tokens):
            tok = tokens[idx]
            if powershell and not cmd_mode and tok.operator and tok.text in ("(", "@("):
                paren_depth += 1
            elif powershell and not cmd_mode and tok.operator and tok.text == ")" and paren_depth > 0:
                paren_depth -= 1
            elif paren_depth == 0 and tok.operator and tok.text in seps:
                break
            stmt.append(tok)
            idx += 1
        sep = tokens[idx].text if idx < len(tokens) else ""
        if not powershell and head in ("for", "select", "case"):
            items.append(Statement("bash_header", stmt, sep=sep, had_prefix=True))
            idx += 1 if idx < len(tokens) else 0
        elif not powershell and sep == "(":
            items.append(Statement("cmd", _reorder_redirects(stmt), sep="", had_prefix=had_prefix))
        else:
            if keep_redirs:
                stmt = _reorder_redirects(stmt)
            items.append(Statement("cmd", stmt, sep=sep, had_prefix=had_prefix, negated=negated))
            idx += 1 if idx < len(tokens) else 0
    return items
