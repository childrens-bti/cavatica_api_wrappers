"""create_task_from_wf_cwl: options-file task names, with the CAVATICA API mocked."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from click.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import create_task_from_wf_cwl as script

APP = "division/project/cellranger-count/1"
WORKFLOW_INPUTS = {"output_basename": "string", "libraries": "string"}


class TestOptionsFileTaskNames(unittest.TestCase):
    def setUp(self):
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        self.created = []

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def create(self, api, task_spec):
        task = SimpleNamespace(id=f"task{len(self.created)}", status="DRAFT",
                               inputs=dict(task_spec["inputs"]), save=lambda: None, **{"name": task_spec["name"]})
        self.created.append(task_spec)
        return task

    def invoke(self, options):
        Path("options.tsv").write_text(options)
        api = mock.MagicMock()
        api.users.me.return_value.username = "user"
        with mock.patch.object(script.hf, "parse_config", return_value=api), \
                mock.patch.object(script.hf, "get_all_files", return_value=[]), \
                mock.patch.object(script.hf, "parse_project", return_value="project"), \
                mock.patch.object(script, "parse_workflow_app",
                                  return_value=(WORKFLOW_INPUTS, {"libraries"}, set())), \
                mock.patch.object(script, "create_task_from_spec", side_effect=self.create):
            return CliRunner().invoke(script.create_task_script, [
                "--profile", "cavatica", "--options_file", "options.tsv", "--out", "new"])

    def test_task_label_names_the_task_and_is_not_an_input(self):
        result = self.invoke(
            "app\toutput_basename\tlibraries\ttask_label\n"
            f"{APP}\titt-1001\tgex:LIB1=BA_AAAAAAAA\tW1\n"
            f"{APP}\titt-1001\tgex:LIB2=BA_BBBBBBBB\tW2\n"
        )
        self.assertEqual(result.exit_code, 0, result.output)
        names = sorted(spec["name"] for spec in self.created)
        self.assertTrue(names[0].startswith("cellranger-count_") and names[0].endswith("_itt-1001_W1"), names)
        self.assertTrue(names[1].endswith("_itt-1001_W2"), names)
        for spec in self.created:
            self.assertNotIn("task_label", spec["inputs"])
            self.assertEqual(spec["inputs"]["output_basename"], "itt-1001")

    def test_without_task_label_names_are_unchanged(self):
        result = self.invoke(f"app\toutput_basename\tlibraries\n{APP}\titt-1001\tgex:LIB1=BA_AAAAAAAA\n")
        self.assertEqual(result.exit_code, 0, result.output)
        (spec,) = self.created
        self.assertRegex(spec["name"], r"^cellranger-count_\d{8}_itt-1001$")

    def test_task_label_with_a_bioassay_id_is_rejected(self):
        result = self.invoke(
            "app\toutput_basename\tlibraries\ttask_label\n"
            f"{APP}\titt-1001\tgex:LIB1=BA_AAAAAAAA\tBA_AAAAAAAA\n"
        )
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("must not contain a Bioassay ID", str(result.exception))
        self.assertEqual(self.created, [])


if __name__ == "__main__":
    unittest.main()
