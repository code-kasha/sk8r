"""Opt-in shell wrappers; never installs or edits a profile."""


def shortcut(shell: str) -> str:
    """Return the ``start`` shell function for ``shell`` (``powershell``, ``bash`` or ``zsh``), with where to put it."""
    if shell == "powershell":
        return (
            "# Add to $PROFILE (create it if needed), then reload your profile.\n"
            "# This replaces the standard start alias; use Start-Process to launch other programs.\n"
            "$startAlias = Get-Alias start -ErrorAction SilentlyContinue\n"
            "if ($startAlias) {\n"
            "    if ($startAlias.Definition -ne 'Start-Process') { throw 'Custom start alias exists; keep it or rename it first.' }\n"
            "    Remove-Item Alias:start -Force -ErrorAction Stop\n"
            "}\n"
            "function start { sk8r start @args }"
        )
    return (
        "# Add to ~/"
        + (".bashrc" if shell == "bash" else ".zshrc")
        + ', then reload your shell.\nstart() { sk8r start "$@"; }'
    )
