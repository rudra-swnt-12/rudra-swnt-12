"""Measure source lines on clean, temporary snapshots of public default branches."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.request import urlopen

LINGUIST_IMAGE = "ghcr.io/github-linguist/linguist@sha256:0e20db0ab73d3362c182c6c706c13783d0f205f9232e7f3eff034bcc4a587a54"
CLOC_VERSION = "2.12"
CLOC_SHA256 = "621592d34f835ef178115a1643f15ebc8e73ec1d47b5484c46376fc15b78f03e"
# cloc can identify docs and data-only config that repo-level Linguist overrides admit.
NON_SOURCE_FORMATS = frozenset({"Markdown", "reStructuredText", "AsciiDoc", "Text",
                                "INI", "TOML", "JSON", "YAML"})
NOTEBOOK_EXTENSIONS = {
    "python": ".py", "ipython": ".py", "r": ".R", "ir": ".R", "julia": ".jl",
    "c": ".c", "c++": ".cpp", "cpp": ".cpp", "go": ".go", "rust": ".rs",
    "javascript": ".js", "typescript": ".ts", "ruby": ".rb", "java": ".java",
    "scala": ".scala", "bash": ".sh", "sh": ".sh", "shell": ".sh", "sql": ".sql",
    "powershell": ".ps1", "html": ".html", "perl": ".pl", "matlab": ".m",
}


@dataclass
class SourceCount:
    lines: dict[str, int] = field(default_factory=dict)
    linguist_bytes: dict[str, int] = field(default_factory=dict)
    notebooks: list[dict] = field(default_factory=list)
    excluded_files: dict[str, str] = field(default_factory=dict)


def prepare_cloc(directory: Path) -> Path:
    url = f"https://raw.githubusercontent.com/AlDanial/cloc/v{CLOC_VERSION}/cloc"
    with urlopen(url, timeout=45) as response:
        source = response.read()
    if hashlib.sha256(source).hexdigest() != CLOC_SHA256:
        raise RuntimeError("Downloaded cloc does not match the pinned SHA-256")
    script = directory / "cloc"
    script.write_bytes(source)
    return script


def environment_roots(tree: dict) -> list[str]:
    """Find Python venv and Conda roots by their own tracked metadata."""
    if tree["truncated"]:
        raise ValueError("GitHub returned a truncated default-branch tree")
    files = {node["path"] for node in tree["tree"] if node["type"] == "blob"}
    roots = set()
    for path in files:
        if path.endswith("/conda-meta/history"):
            roots.add(path.removesuffix("/conda-meta/history"))
        elif path.endswith("/pyvenv.cfg"):
            root = path.removesuffix("/pyvenv.cfg")
            if any(f"{root}/{name}" in files for name in ("bin/activate", "Scripts/activate", "Scripts/activate.bat")):
                roots.add(root)
    return [root for root in sorted(roots)
            if not any(root.startswith(parent + "/") for parent in roots - {root})]


def notebook_extension(language: str) -> str | None:
    name = language.strip().lower()
    if re.fullmatch(r"(?:i?python|julia)[ -]?\d+(?:\.\d+)*", name):
        name = re.split(r"[\d -]", name)[0]
    return NOTEBOOK_EXTENSIONS.get(name)


def notebook_cells(path: Path) -> tuple[list[tuple[str, str]], int]:
    """Read executable cells only; return source and extension without executing."""
    notebook = json.loads(path.read_text(encoding="utf-8-sig"))
    metadata = notebook.get("metadata", {})
    info = metadata.get("language_info", {})
    kernel = metadata.get("kernelspec", {})
    kernel_names = (info.get("name"), kernel.get("language"), kernel.get("name"))
    extension = next((candidate for name in kernel_names if isinstance(name, str)
                      if (candidate := notebook_extension(name))), None)
    cells = notebook.get("cells")
    if cells is None:
        cells = [cell for sheet in notebook.get("worksheets", []) for cell in sheet.get("cells", [])]
    sources = []
    unknown = 0
    for cell in cells:
        if cell.get("cell_type") != "code":
            continue
        value = cell.get("source", cell.get("input", ""))
        source = "".join(value) if isinstance(value, list) else value
        if not source.strip():
            continue
        cell_label = cell.get("metadata", {}).get("vscode", {}).get("languageId") or cell.get("language")
        suffix = notebook_extension(cell_label) if isinstance(cell_label, str) else None
        suffix = suffix or extension
        # Language-switching cell magics explicitly declare a different language.
        magic = re.match(r"^[ \t]*%%(\w+)(?:[ \t]+([^\r\n]*))?[^\S\r\n]*(?:\r?\n|$)", source)
        if magic:
            name = magic[1].lower()
            if name == "script" and magic[2]:
                name = magic[2].split()[0] if magic[2].split() else name
            if name in {"bash", "sh", "javascript", "html", "sql", "r", "python", "python3",
                        "ruby", "perl", "julia", "powershell"}:
                suffix = notebook_extension(name)
                source = source[magic.end():]
        if suffix:
            sources.append((suffix, source))
        else:
            unknown += 1
    return sources, unknown


def _run(command: list[str], *, cwd: Path | None = None,
         input_text: str | None = None) -> str:
    # Only public Git data is needed; do not forward a dashboard token to Git or Docker.
    env = {key: value for key, value in os.environ.items()
           if key not in {"GH_TOKEN", "GITHUB_TOKEN"}}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(command, cwd=cwd, input=input_text, text=True, check=True,
                          stdout=subprocess.PIPE, env=env, timeout=180).stdout


def _sparse_exclusion(path: str) -> str:
    if "\n" in path or "\r" in path:
        raise ValueError("An environment path cannot be expressed in a sparse checkout")
    return "!/" + re.sub(r"([\\*?\[\] ])", r"\\\1", path) + "/"


def count_files(repo: Path, directory: Path, cloc: Path, paths: set[str]) -> SourceCount:
    result = SourceCount()
    source_files = {}
    notebooks = {}
    for relative in sorted(paths):
        path = repo / relative
        if not path.resolve().is_relative_to(repo.resolve()) or path.is_symlink():
            result.excluded_files[relative] = "symbolic link"
            continue
        if path.suffix.lower() != ".ipynb":
            source_files[str(path)] = relative
            continue
        sources, unknown = notebook_cells(path)
        notebooks[relative] = {"path": relative, "extracted_cells": len(sources),
                               "unknown_language_cells": unknown, "lines": {}}
        for index, (suffix, source) in enumerate(sources):
            cell_file = directory / f"cell-{len(notebooks)}-{index}{suffix}"
            cell_file.write_text(source, encoding="utf-8")
            source_files[str(cell_file)] = relative
    result.notebooks = list(notebooks.values())
    if not source_files:
        return result
    files = directory / "cloc-files.txt"
    if any("\r" in path or "\n" in path for path in source_files):
        raise ValueError("A source path cannot be expressed in a cloc file list")
    files.write_text("\n".join(source_files) + "\n", encoding="utf-8")
    raw = _run(["perl", str(cloc), "--quiet", "--json", "--by-file",
                "--skip-uniqueness", f"--list-file={files}"])
    counts = json.loads(raw) if raw.strip() else {}
    total = Counter()
    notebook_counts = {path: Counter() for path in notebooks}
    for filename, relative in source_files.items():
        row = counts.get(filename)
        if row is None:
            reason = "cloc did not classify this file" if relative not in notebooks else "cloc skipped extracted code"
            result.excluded_files[relative] = reason
            continue
        language, lines = row["language"], row["code"]
        if language in NON_SOURCE_FORMATS:
            result.excluded_files[relative] = f"non-source format ({language})"
            continue
        if type(lines) is not int or lines < 0:
            raise ValueError(f"Invalid cloc line count for {relative}")
        if lines:
            total[language] += lines
            if relative in notebooks:
                notebook_counts[relative][language] += lines
    for path, counts in notebook_counts.items():
        notebooks[path]["lines"] = dict(counts)
    result.lines = dict(total)
    return result


def count_source_lines(login: str, name: str, branch: str, oid: str,
                       excluded: list[str], *, cloc: Path) -> SourceCount:
    """Use Linguist to select tracked source files, then cloc to measure SLOC."""
    if not all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in (login, name)):
        raise ValueError("Invalid repository path")
    git = ["git", "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null"]
    with tempfile.TemporaryDirectory(prefix="profile-sloc-") as tmp:
        directory = Path(tmp).resolve()
        repo = directory / "source"
        _run(git + ["clone", "--quiet", "--no-checkout", "--filter=blob:none", "--depth=1",
                    "--single-branch", "--branch", branch, "--",
                    f"https://github.com/{login}/{name}.git", str(repo)])
        if _run(git + ["rev-parse", "HEAD"], cwd=repo).strip() != oid:
            raise RuntimeError(f"{name}: default branch changed during language analysis")
        commit = oid
        if excluded:
            patterns = "\n".join(["/*", *(_sparse_exclusion(path) for path in excluded)]) + "\n"
            _run(git + ["sparse-checkout", "set", "--no-cone", "--stdin"], cwd=repo, input_text=patterns)
        _run(git + ["checkout", "--quiet", "--detach", oid], cwd=repo)
        if excluded:
            _run(git + ["rm", "--quiet", "-r", "-f", "--cached", "--sparse", "--", *excluded], cwd=repo)
            tree = _run(git + ["write-tree"], cwd=repo).strip()
            commit = _run(git + ["-c", "user.name=Profile dashboard", "-c",
                                "user.email=dashboard@example.invalid", "commit-tree", tree,
                                "-m", "Source tree for Linguist"], cwd=repo).strip()
        # Rugged requires the container user to own the mounted Git checkout.
        owner = repo.stat()
        raw = _run(["docker", "run", "--rm", "--platform", "linux/amd64", "--network", "none",
                    "--user", f"{owner.st_uid}:{owner.st_gid}", "--read-only",
                    "--mount", f"type=bind,source={repo},target=/source,readonly",
                    "--workdir", "/source", LINGUIST_IMAGE, "github-linguist",
                    "--rev", commit, "--breakdown", "--json"])
        inventory = json.loads(raw)
        paths = {path for info in inventory.values() for path in info["files"]}
        result = count_files(repo, directory, cloc, paths)
        result.linguist_bytes = {language: info["size"] for language, info in inventory.items()}
        tracked = _run(git + ["ls-files", "-z"], cwd=repo).split("\0")
        result.excluded_files.update({path: "not in Linguist source inventory"
                                      for path in tracked if path and path not in paths})
        return result
