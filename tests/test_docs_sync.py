"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium), Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

import sk8r
from sk8r import docs as sk8r_docs

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_PKG = REPO_ROOT / "src" / "sk8r"
SRC_CORE = SRC_PKG / "core"
DOCS_ROOT = SRC_PKG / "docs"
DECISION_HEADING_RE = re.compile(r"^###\s+([A-Z]+-D\d+):", re.MULTILINE)
DECISION_REF_RE = re.compile(r"\b([A-Z]+-D\d+)\b")
QUIRK_ROW_RE = re.compile(r"^\|\s*(Q\d+)\s*\|", re.MULTILINE)
QUIRK_REF_RE = re.compile(r"\b(Q\d+)\b")
TESTED_REF_RE = re.compile(r"\[Tested:\s*([A-Za-z_][A-Za-z0-9_]*)\]")
SYMBOL_ROW_RE = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*`([^`]+\.py)`\s*\|\s*([^|]+)\|")


def _all_python_files() -> list[Path]:
    files: list[Path] = []
    for base in (REPO_ROOT / "src", REPO_ROOT / "tests"):
        if base.exists():
            files.extend(sorted(base.rglob("*.py")))
    return files


def _extract_header_line(module_doc: str, key: str) -> str | None:
    prefix = f"{key}:"
    for line in module_doc.splitlines():
        if line.startswith(prefix):
            return line.split(prefix, 1)[1].strip()
    return None


def _is_dataclass(node: ast.ClassDef) -> bool:
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name) and dec.id == "dataclass":
            return True
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) and dec.func.id == "dataclass":
            return True
        if isinstance(dec, ast.Attribute) and dec.attr == "dataclass":
            return True
        if (
            isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr == "dataclass"
        ):
            return True
    return False


def _collect_symbols(py_path: Path) -> tuple[set[str], set[str]]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    all_symbols: set[str] = set()
    public_symbols: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            all_symbols.add(node.name)
            if not node.name.startswith("_"):
                public_symbols.add(node.name)
        elif isinstance(node, ast.ClassDef):
            all_symbols.add(node.name)
            is_dc = _is_dataclass(node)
            if not node.name.startswith("_"):
                public_symbols.add(node.name)
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qualified = f"{node.name}.{item.name}"
                    all_symbols.add(qualified)
                    if not node.name.startswith("_") and not item.name.startswith("_") and not is_dc:
                        public_symbols.add(qualified)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    all_symbols.add(target.id)
                    if target.id.isupper() and not target.id.startswith("_"):
                        public_symbols.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name = node.target.id
            all_symbols.add(name)
            if name.isupper() and not name.startswith("_"):
                public_symbols.add(name)
    return all_symbols, public_symbols


def _parse_symbol_map(md_text: str) -> list[tuple[str, str, str]]:
    in_section = False
    rows: list[tuple[str, str, str]] = []
    for line in md_text.splitlines():
        if line.startswith("## "):
            in_section = line.strip() == "## Symbol map"
            continue
        if not in_section:
            continue
        match = SYMBOL_ROW_RE.match(line.strip())
        if match:
            rows.append((match.group(1), match.group(2), match.group(3).strip()))
    return rows


DOCS_LOCAL_PREFIX = "src/sk8r/docs/"


def _source_files_for_code_doc(doc_path: Path) -> tuple[Path, list[Path]]:
    rel = doc_path.relative_to(DOCS_ROOT / "code")
    target = SRC_PKG / rel.with_suffix("")
    if target.is_dir():
        return target, sorted(p for p in target.rglob("*.py") if p.name != "__init__.py")
    single = target.with_suffix(".py")
    if single.is_file():
        return single.parent, [single]
    return target.parent, []


def _all_test_names() -> set[str]:
    names: set[str] = set()
    for path in sorted((REPO_ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                names.add(node.name)
    return names


class DocsSyncTests(unittest.TestCase):
    def test_docs_accessor_reads_and_validates_topics(self) -> None:
        self.assertIs(sk8r.docs, sk8r_docs)
        topics = sk8r_docs.list_topics()
        for expected in (
            "INDEX.md",
            "code/cli.md",
            "code/context.md",
            "code/mcp.md",
            "code/core/connection.md",
            "code/core/doctor.md",
            "code/core/errors.md",
            "code/core/git.md",
            "code/core/messages.md",
            "code/core/paths.md",
            "code/core/records.md",
            "code/core/safewrite.md",
            "code/core/settings.md",
            "code/core/setup.md",
            "code/core/undo.md",
            "using/context.md",
            "using/mcp.md",
            "using/privacy.md",
            "using/records.md",
            "using/recovery.md",
            "using/setup.md",
        ):
            self.assertIn(expected, topics)
        self.assertIn("sk8r Docs Index", sk8r_docs.read("INDEX.md"))
        self.assertIn("GIT-D1", sk8r_docs.read("code/core/git.md"))
        for bad in ("", "/INDEX.md", "../pyproject.toml", "code\\core\\git.md", "a:b.md"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sk8r_docs.read(bad)
        with self.assertRaises(FileNotFoundError):
            sk8r_docs.read("code/core/does_not_exist.md")

    def test_every_python_module_docs_header_exists_in_package_docs(self) -> None:
        topics = set(sk8r_docs.list_topics())
        for path in _all_python_files():
            rel = str(path.relative_to(REPO_ROOT))
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            module_doc = ast.get_docstring(tree)
            with self.subTest(file=rel):
                self.assertIsNotNone(module_doc)
                assert module_doc is not None
                docs_ref = _extract_header_line(module_doc, "Docs")
                self.assertIsNotNone(docs_ref, f"Missing Docs: line in {rel}")
                self.assertIsNone(
                    _extract_header_line(module_doc, "Local"),
                    f"Unexpected Local: line in {rel}",
                )
                assert docs_ref is not None
                self.assertTrue(
                    docs_ref.startswith(DOCS_LOCAL_PREFIX),
                    f"Docs: header must start with {DOCS_LOCAL_PREFIX!r} in {rel}",
                )
                self.assertTrue(
                    (REPO_ROOT / docs_ref).is_file(),
                    f"Docs: target {docs_ref!r} missing on disk for {rel}",
                )
                topic = docs_ref.removeprefix(DOCS_LOCAL_PREFIX)
                self.assertIn(topic, topics, f"Docs: target {topic!r} missing from package docs for {rel}")

    def test_decision_ids_unique_and_tested_citations_exist(self) -> None:
        known_tests = _all_test_names()
        seen_decisions: dict[str, str] = {}
        for topic in sk8r_docs.list_topics():
            text = sk8r_docs.read(topic)
            for decision_id in DECISION_HEADING_RE.findall(text):
                self.assertNotIn(
                    decision_id,
                    seen_decisions,
                    f"Duplicate decision ID {decision_id} in {topic} and {seen_decisions.get(decision_id)}",
                )
                seen_decisions[decision_id] = topic
            for cited_test in TESTED_REF_RE.findall(text):
                self.assertIn(
                    cited_test,
                    known_tests,
                    f"Doc {topic} cites unknown test [Tested: {cited_test}]",
                )

    def test_code_docs_symbol_maps_stay_bidirectionally_in_sync(self) -> None:
        code_docs = sorted((DOCS_ROOT / "code").rglob("*.md"))
        self.assertGreater(len(code_docs), 0)
        for doc_path in code_docs:
            text = doc_path.read_text(encoding="utf-8")
            decisions = set(DECISION_HEADING_RE.findall(text))
            quirks = set(QUIRK_ROW_RE.findall(text))
            rows = _parse_symbol_map(text)
            self.assertGreater(len(rows), 0, f"Empty Symbol map in {doc_path.name}")

            base_dir, source_files = _source_files_for_code_doc(doc_path)
            symbols_by_file = {
                p.relative_to(base_dir).as_posix(): _collect_symbols(p) for p in source_files
            }
            mapped_by_file: dict[str, set[str]] = {}

            for symbol, filename, refs in rows:
                with self.subTest(doc=doc_path.name, symbol=symbol, file=filename):
                    self.assertIn(filename, symbols_by_file, f"{filename} not found in {base_dir}")
                    all_syms, _ = symbols_by_file[filename]
                    self.assertIn(symbol, all_syms, f"Mapped symbol {symbol} missing in {filename}")
                    mapped_by_file.setdefault(filename, set()).add(symbol)
                    for ref in DECISION_REF_RE.findall(refs):
                        self.assertIn(ref, decisions, f"{symbol} cites unknown decision {ref}")
                    for qref in QUIRK_REF_RE.findall(refs):
                        self.assertIn(qref, quirks, f"{symbol} cites unknown quirk {qref}")

            for filename, (_, public_syms) in symbols_by_file.items():
                mapped = mapped_by_file.get(filename, set())
                missing = sorted(public_syms - mapped)
                with self.subTest(doc=doc_path.name, file=filename):
                    self.assertEqual(
                        missing,
                        [],
                        f"Undocumented public symbols in {filename} for {doc_path.name}: {missing}",
                    )


if __name__ == "__main__":
    unittest.main()
