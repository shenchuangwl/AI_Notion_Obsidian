"""Tests for .github/scripts/run_tests.py (the CI runner of the offline suite).

Run from the repository root: python3 -I -B -m unittest discover -s .github/scripts/tests -v
These tests never run the real suite and never touch notion-obsidian/.
"""
import ast
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))  # python3 -I does not add the script directory
import run_tests  # noqa: E402


def sample_case():
    """A TestCase class made on demand, so that unittest discovery does not collect it."""
    class Sample(unittest.TestCase):
        def test_reads_outside_file(self):
            raise FileNotFoundError("IMPL_CONTRACT.md")

        def test_other(self):
            pass

        def test_fails(self):
            self.fail("boom")
    return Sample


def test_methods(module: str) -> set[str]:
    """Class.method names defined in a module of the offline suite (read with ast: no imports needed)."""
    tree = ast.parse((run_tests.TESTS / f"{module}.py").read_text(encoding="utf-8"))
    return {f"{c.name}.{f.name}" for c in tree.body if isinstance(c, ast.ClassDef)
            for f in c.body if isinstance(f, ast.FunctionDef)}


class SkipExternalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        sample = sample_case()
        self.suite = unittest.TestSuite([unittest.TestSuite([sample("test_reads_outside_file")]),
                                         sample("test_other")])
        self.rule = (sample("test_reads_outside_file").id(), "ext/IMPL_CONTRACT.md", "not in the repository")

    def run_suite(self):
        result = unittest.TestResult()
        self.suite.run(result)
        return result

    def test_skipped_while_the_file_is_absent(self):
        self.assertTrue(run_tests.skip_external(self.suite, self.tmp, self.rule))
        result = self.run_suite()
        self.assertEqual((result.testsRun, len(result.errors), len(result.failures)), (2, 0, 0))
        self.assertEqual([(t.id(), why) for t, why in result.skipped], [(self.rule[0], "not in the repository")])

    def test_runs_normally_when_the_file_exists(self):
        (self.tmp / "ext").mkdir()
        (self.tmp / "ext/IMPL_CONTRACT.md").write_text("x", encoding="utf-8")
        self.assertFalse(run_tests.skip_external(self.suite, self.tmp, self.rule))
        result = self.run_suite()
        self.assertEqual((len(result.errors), len(result.skipped)), (1, 0))

    def test_rule_must_match_exactly_one_test(self):
        with self.assertRaisesRegex(LookupError, "found 0 times"):
            run_tests.skip_external(self.suite, self.tmp, ("x.Y.test_z", "ext/a", "r"))
        self.suite.addTest(sample_case()("test_reads_outside_file"))
        with self.assertRaisesRegex(LookupError, "found 2 times"):
            run_tests.skip_external(self.suite, self.tmp, self.rule)


class VerdictTests(unittest.TestCase):
    """The pass/fail decision that makes the runner a release gate."""

    def result(self, *names, skips=()):
        sample = sample_case()
        suite = unittest.TestSuite([sample(n) for n in names])
        for name, reason in skips:
            test = sample(name)
            setattr(test, name, unittest.skip(reason)(getattr(test, name)))
            suite.addTest(test)
        result = unittest.TestResult()
        suite.run(result)
        return result

    def test_only_expected_skips_pass(self):
        result = self.result("test_other", skips=[("test_reads_outside_file", "absent")])
        with mock.patch.object(run_tests, "EXPECTED_SKIPS", {result.skipped[0][0].id()}):
            code, lines = run_tests.verdict(result)
        self.assertEqual(code, 0)
        self.assertIn("预期（expected）", lines[1])

    def test_unexpected_skips_fail_unless_allowed(self):
        result = self.result("test_other", skips=[("test_reads_outside_file", "node not installed")])
        code, lines = run_tests.verdict(result)
        self.assertEqual(code, 1)
        self.assertIn("意外（unexpected）", lines[1])
        self.assertIn("1 项意外跳过", lines[-1])
        code, lines = run_tests.verdict(result, allow_extra_skips=True)
        self.assertEqual(code, 0)
        self.assertIn("只警告", lines[-1])

    def test_failures_and_empty_runs_fail(self):
        self.assertEqual(run_tests.verdict(self.result("test_other", "test_fails"))[0], 1)
        self.assertEqual(run_tests.verdict(self.result("test_reads_outside_file"))[0], 1)
        self.assertEqual(run_tests.verdict(self.result("test_fails"), allow_extra_skips=True)[0], 1)
        code, lines = run_tests.verdict(self.result())
        self.assertEqual((code, lines[-1]), (1, "没有运行任何测试（no tests ran）"))


class ListsMatchTheSuiteTests(unittest.TestCase):
    """EXTERNAL_INPUT and EXPECTED_SKIPS must keep naming real tests of the offline suite."""

    def test_expected_skips_exist(self):
        for test_id in sorted(run_tests.EXPECTED_SKIPS):
            module, name = test_id.split(".", 1)
            with self.subTest(test=test_id):
                self.assertIn(name, test_methods(module))

    def test_external_input_rule(self):
        test_id, path, _ = run_tests.EXTERNAL_INPUT
        module, cls, method = test_id.split(".")
        source = (run_tests.TESTS / f"{module}.py").read_text(encoding="utf-8")
        func = next(f for c in ast.parse(source).body if isinstance(c, ast.ClassDef) and c.name == cls
                    for f in c.body if isinstance(f, ast.FunctionDef) and f.name == method)
        self.assertIn(Path(path).name, ast.get_source_segment(source, func))
        self.assertFalse((ROOT / path).exists(), "the file is in the repository now: drop the rule")
        self.assertIn(test_id, run_tests.EXPECTED_SKIPS)


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = self.tmp / "notion-obsidian"
        (self.work / "state").mkdir(parents=True)
        (self.work / "config").mkdir()
        (self.work / "config/writeback.json").write_text("{}", encoding="utf-8")

    def problems(self, env=None):
        return run_tests.environment_problems({"PATH": "/usr/bin:/bin", **(env or {})}, self.work, self.tmp)

    def test_clean(self):
        self.assertEqual(self.problems(), [])

    def test_agent_and_ci_variables(self):
        for name in ("CI", "GITHUB_ACTIONS", "CLAUDECODE", "AI_AGENT", "CLAUDE_CODE_ENTRYPOINT"):
            with self.subTest(name=name):
                (problem,) = self.problems({name: "1"})
                self.assertIn(name, problem)
                self.assertIn("env -i", problem)

    def test_site_config(self):
        self.assertIn("site.json", self.problems({run_tests.SITE_ENV: "/x/site.json"})[0])
        os.symlink("missing.json", self.work / "config/site.json")  # dangling: site_config treats it as an error
        self.assertIn("site.json", self.problems()[0])

    def test_fixtures(self):
        (self.work / "config/writeback.json").unlink()
        self.assertIn("夹具", self.problems()[0])


class MainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = self.tmp / "notion-obsidian"
        (self.work / "state").mkdir(parents=True)
        (self.work / "config").mkdir()
        (self.tmp / "examples").mkdir()
        for p in (self.work / "config/writeback.json", self.tmp / "examples/writeback.example.json"):
            p.write_text("{}", encoding="utf-8")
        self.tests = self.work / "tools/tests"
        self.tests.mkdir(parents=True)
        # Discovery imports the sample modules by name and adds their directory to sys.path: undo both, so the
        # next test can use the same module names from another directory.
        saved_path, saved_modules = sys.path[:], set(sys.modules)
        self.addCleanup(lambda: [sys.modules.pop(m) for m in set(sys.modules) - saved_modules])
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), saved_path))

    def main(self, *argv):
        err = io.StringIO()
        clean = {k: v for k, v in os.environ.items()
                 if k not in run_tests.AGENT_ENV_VARS and not k.startswith(run_tests.AGENT_ENV_PREFIXES)}
        with mock.patch.object(run_tests, "ROOT", self.tmp), mock.patch.object(run_tests, "WORK", self.work), \
                mock.patch.object(run_tests, "TESTS", self.tests), mock.patch.dict(os.environ, clean, clear=True), \
                mock.patch("sys.stderr", err):
            code = run_tests.main(list(argv))
        return code, err.getvalue()

    def test_refuses_in_a_ci_environment_without_running_tests(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"CI": "true"}), mock.patch("sys.stderr", err), \
                mock.patch.object(run_tests.unittest, "TestLoader") as loader:
            self.assertEqual(run_tests.main([]), 2)
        loader.assert_not_called()
        self.assertIn("拒绝运行", err.getvalue())

    def test_stale_rule_is_refused(self):
        (self.tests / "test_ok.py").write_text("import unittest\nclass T(unittest.TestCase):\n"
                                               "    def test_a(self):\n        pass\n", encoding="utf-8")
        code, err = self.main()
        self.assertEqual(code, 2)
        self.assertIn("EXTERNAL_INPUT 与测试不符", err)

    def test_import_errors_are_reported_not_blamed_on_the_rule(self):
        (self.tests / "test_v2_mode_guidance.py").write_text("import no_such_module_here\n", encoding="utf-8")
        (self.tests / "test_ok.py").write_text("import unittest\nclass T(unittest.TestCase):\n"
                                               "    def test_a(self):\n        pass\n", encoding="utf-8")
        code, err = self.main()
        self.assertEqual(code, 1)
        self.assertIn("导入失败（import errors）", err)
        self.assertIn("no_such_module_here", err)
        self.assertNotIn("EXTERNAL_INPUT 与测试不符", err)


if __name__ == "__main__":
    unittest.main()
