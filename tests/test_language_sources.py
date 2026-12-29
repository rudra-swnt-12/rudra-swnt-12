import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from language_sources import environment_roots, _sparse_exclusion


class TestEnvironmentRoots(unittest.TestCase):
    def test_detects_only_tracked_python_and_conda_environments(self):
        paths = [
            "project/.venv/pyvenv.cfg", "project/.venv/bin/activate",
            "project/.venv/nested/conda-meta/history", "env/conda-meta/history",
            "win/Scripts/activate.bat", "win/pyvenv.cfg", "tests/pyvenv.cfg",
            "src/vendor/example.py", "src/build.py",
        ]
        tree = {"truncated": False, "tree": [{"type": "blob", "path": path} for path in paths]}
        self.assertEqual(environment_roots(tree), ["env", "project/.venv", "win"])

    def test_rejects_incomplete_trees(self):
        with self.assertRaisesRegex(ValueError, "truncated"):
            environment_roots({"truncated": True, "tree": []})

    def test_sparse_exclusion_treats_directory_names_literally(self):
        self.assertEqual(_sparse_exclusion("test data/venv[1]"), r"!/test\ data/venv\[1\]/")

class TestNotebookCounting(unittest.TestCase):
    def test_accepts_only_code_cells_and_attributes_mixed_cell_magic(self):
        import json
        import tempfile
        from language_sources import notebook_cells
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "example.ipynb"
            contents = json.dumps({
                "nbformat": 4, "metadata": {"kernelspec": {"name": "python3"}},
                "cells": [
                    {"cell_type": "markdown", "source": ["ignored"], "attachments": {"png": "ignored"}},
                    {"cell_type": "raw", "source": "ignored"},
                    {"cell_type": "code", "source": ["x = 1\n", "# comment\n"],
                     "outputs": [{"text": ["not code"]}]},
                    {"cell_type": "code", "source": "%%bash\necho hello\n"},
                    {"cell_type": "code", "source": "\n  "},
                ],
            })
            file.write_text(contents)
            self.assertEqual(notebook_cells(file), ([(".py", "x = 1\n# comment\n"),
                                                     (".sh", "echo hello\n")], 0))
            self.assertEqual(file.read_text(), contents)

    def test_unknown_kernel_is_counted_as_unclassified_not_guessed(self):
        import tempfile
        from language_sources import notebook_cells
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "unknown.ipynb"
            file.write_text('{"cells":[{"cell_type":"code","source":"something"}]}')
            self.assertEqual(notebook_cells(file), ([], 1))

    def test_cloc_receives_each_code_cell_once_and_never_the_notebook_json(self):
        import json
        import tempfile
        from unittest.mock import patch
        from language_sources import count_files
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            repo = directory / "repo"
            repo.mkdir()
            (repo / "normal.py").write_text("# comment\nx = 1\n")
            notebook = repo / "example.ipynb"
            notebook.write_text(json.dumps({
                "metadata":{"language_info":{"name":"python"}},
                "cells":[
                    {"cell_type":"code","source":"# comment\n\nx = 1\n"},
                    {"cell_type":"code","source":"# comment\n\nx = 1\n"},
                ],
            }))

            def run(command):
                self.assertIn("--skip-uniqueness", command)
                listing = Path(next(arg.split("=", 1)[1] for arg in command
                                    if arg.startswith("--list-file=")))
                filenames = listing.read_text().splitlines()
                self.assertEqual(len(filenames), 3)
                self.assertNotIn(str(notebook), filenames)
                return json.dumps({name:{"language":"Python","code":1,"blank":1,"comment":1}
                                   for name in filenames})

            with patch("language_sources._run", side_effect=run):
                result = count_files(repo, directory, Path("cloc"), {"normal.py", "example.ipynb"})
            self.assertEqual(result.lines, {"Python": 3})
            self.assertEqual(result.notebooks[0]["lines"], {"Python": 2})

    def test_documentation_and_data_only_config_do_not_enter_count(self):
        import json
        import tempfile
        from unittest.mock import patch
        from language_sources import count_files
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            repo = directory / "source"
            repo.mkdir()
            for name in ("doc.md", "pyproject.toml", "main.py"):
                (repo / name).write_text("example")
            mocked = {str(repo / name): {"language": lang, "code": 6}
                      for lang, name in (("Markdown", "doc.md"), ("TOML", "pyproject.toml"),
                                         ("Python", "main.py"))}
            with patch("language_sources._run", return_value=json.dumps(mocked)):
                result = count_files(repo, directory, Path("cloc"), set(p.name for p in repo.iterdir()))
            self.assertEqual(result.lines, {"Python": 6})
            self.assertEqual(result.excluded_files, {
                "doc.md": "non-source format (Markdown)",
                "pyproject.toml": "non-source format (TOML)",
            })
