#!/usr/bin/env python3
"""Run the offline unittest suite (notion-obsidian/tools/tests) the way CI and the release workflow do.

It replaces `-m unittest discover ...` in the command of the developer guide, section 4.1; the fixtures and the
`env -i` environment stay as documented there:

    mkdir -p notion-obsidian/state notion-obsidian/config
    cp examples/writeback.example.json notion-obsidian/config/writeback.json
    T=$(mktemp -d) && mkdir -p "$T/home" "$T/tmp"
    env -i PATH=/usr/bin:/bin HOME="$T/home" TMPDIR="$T/tmp" LANG=C.UTF-8 \\
      /usr/bin/python3 -I -B .github/scripts/run_tests.py

Discovery and the runner settings are those of `python3 -I -B -m unittest discover -s notion-obsidian/tools/tests
-p 'test_*.py'`. Two additions make the result usable as a release gate:
1. EXTERNAL_INPUT names the one test that reads a file which is not in the repository. While that file is absent the
   test is reported as skipped with the reason, instead of the documented "1 expected error".
2. Every skipped test must be in EXPECTED_SKIPS (the 8 documented skips and the test above). Any other skip means
   the environment lost coverage (no node, no pexpect, a shallow clone, running as root, ...), and the run fails
   unless --allow-extra-skips is given (for example on a machine without node).
"""
from __future__ import annotations

import argparse
import filecmp
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "notion-obsidian"
TESTS = WORK / "tools" / "tests"
SITE_ENV = "NOTION_OBSIDIAN_SITE_CONFIG"
AGENT_ENV_VARS = ("CLAUDECODE", "AI_AGENT", "CI", "GITHUB_ACTIONS")  # as in tools/wb_gate.py
AGENT_ENV_PREFIXES = ("CLAUDE_CODE_",)

EXTERNAL_INPUT = (
    "test_v2_mode_guidance.ModeHelp.test_binding_contract_records_both_decisions",
    "notion-obsidian/_resume_20261118/impl/IMPL_CONTRACT.md",
    "reads IMPL_CONTRACT.md, an internal document that is not in the repository (developer guide 4.1: "
    "the one expected error of the documented command)",
)
EXPECTED_SKIPS = frozenset({
    EXTERNAL_INPUT[0],
    # developer guide 4.4: the specification and README-DEV.txt exist only in the development sandbox
    "test_docs_consistency.DeployRunbookTests.test_documented_export_db_commands_restore_the_old_publisher",
    "test_docs_consistency.DeployRunbookTests.test_rollback_moves_every_new_state_file",
    "test_docs_consistency.DeployRunbookTests.test_runbook_covers_state_not_only_tools",
    "test_docs_consistency.SpecV13ConsistencyTests.test_adoption_publish_rule_is_l16",
    "test_docs_consistency.SpecV13ConsistencyTests.test_sortspec_statement_matches_generator",
    # developer guide 4.1: these need the sandbox vault and state/export.db
    "test_wb_scan.TestSandboxSmoke.test_sandbox_vault_copy_scans_clean",
    "test_wb_state.ExportDbTests.test_on_copy_of_already_migrated_export_db",
    "test_wb_state.ExportDbTests.test_on_copy_of_sandbox_export_db",
})


def say(message: str) -> None:
    print(f"[run_tests] {message}", file=sys.stderr, flush=True)


def iter_tests(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from iter_tests(item)
        else:
            yield item


def skip_external(suite, root: Path | None = None, rule: tuple[str, str, str] = EXTERNAL_INPUT) -> bool:
    """Mark the rule's test as skipped while its input file is absent; True if it was marked.

    The test must be found exactly once, so the rule cannot silently stop matching after a rename."""
    root = ROOT if root is None else root
    test_id, path, reason = rule
    found = [t for t in iter_tests(suite) if t.id() == test_id]
    if len(found) != 1:
        raise LookupError(f"{test_id}: found {len(found)} times, expected once")
    if (root / path).exists():
        return False
    test = found[0]
    name = test._testMethodName
    # TestCase.run() looks the method up on the instance and reports it as skipped without running setUp.
    setattr(test, name, unittest.skip(reason)(getattr(test, name)))
    return True


def environment_problems(env=None, work: Path | None = None, root: Path | None = None) -> list[str]:
    env = os.environ if env is None else env
    work = WORK if work is None else work  # looked up at call time, not when the function is defined
    root = ROOT if root is None else root
    problems = []
    agent = sorted(k for k in env if k in AGENT_ENV_VARS or k.startswith(AGENT_ENV_PREFIXES))
    if agent:
        problems.append(f"环境里有 {', '.join(agent)}：请按开发者指南 §4.1 在 env -i 精简环境中运行"
                        f"（run under env -i; the owner-terminal checks react to these variables）")
    site = work / "config" / "site.json"
    if os.path.lexists(site) or env.get(SITE_ENV):
        shown = site.relative_to(root) if site.is_relative_to(root) else site
        problems.append(f"测试按默认站点配置运行，请先移走 {shown} 或取消 {SITE_ENV}"
                        "（developer guide 8.4: no site configuration）")
    if not (work / "state").is_dir() or not (work / "config" / "writeback.json").is_file():
        problems.append("缺少测试夹具 notion-obsidian/state/ 和 notion-obsidian/config/writeback.json，"
                        "按开发者指南 §4.1 先创建（fixtures missing）")
    return problems


def verdict(result: unittest.TestResult, allow_extra_skips: bool = False) -> tuple[int, list[str]]:
    """Exit code and report lines: failures, errors, no tests at all and unexpected skips fail the run."""
    lines = [f"跳过 {len(result.skipped)} 项（skipped）："]
    extra = []
    for test, reason in sorted(result.skipped, key=lambda s: s[0].id()):
        expected = test.id() in EXPECTED_SKIPS
        if not expected:
            extra.append(test.id())
        lines.append(f"  {'预期（expected）' if expected else '意外（unexpected）'} {test.id()} — {reason}")
    if result.testsRun == 0:
        return 1, lines + ["没有运行任何测试（no tests ran）"]
    if extra:
        lines.append(f"{len(extra)} 项意外跳过（unexpected skips）：测试环境少了 node、pexpect、完整的 git 历史，"
                     "或以 root 运行" + ("；--allow-extra-skips：只警告" if allow_extra_skips else ""))
        if not allow_extra_skips:
            return 1, lines
    return (0 if result.wasSuccessful() else 1), lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="运行全部离线测试（开发者指南 §4.1）/ run the offline test suite")
    ap.add_argument("-v", "--verbose", action="store_true", help="逐项显示测试名 / list every test")
    ap.add_argument("--allow-extra-skips", action="store_true",
                    help="不在预期列表里的跳过只警告 / unexpected skips only warn (e.g. no node here)")
    a = ap.parse_args(argv)
    problems = environment_problems()
    if problems:
        for p in problems:
            say(f"拒绝运行（refused）：{p}")
        return 2
    example = ROOT / "examples" / "writeback.example.json"
    if not filecmp.cmp(WORK / "config" / "writeback.json", example, shallow=False):
        say("注意：notion-obsidian/config/writeback.json 与 examples/writeback.example.json 不同（fixture differs）")
    loader = unittest.TestLoader()
    suite = loader.discover(str(TESTS), pattern="test_*.py")
    try:
        if skip_external(suite):
            say(f"{EXTERNAL_INPUT[0]} 记为跳过（reported as skipped）：{EXTERNAL_INPUT[2]}")
    except LookupError as e:
        if not loader.errors:
            say(f"拒绝运行（refused）：EXTERNAL_INPUT 与测试不符（{e}），请更新 .github/scripts/run_tests.py")
            return 2
        # A module failed to import; the run reports it (with its traceback) as an error.
        say("有测试模块导入失败（import errors），详见下面的 ERROR（see the errors below）")
    runner = unittest.TextTestRunner(verbosity=2 if a.verbose else 1, buffer=False,
                                     warnings=None if sys.warnoptions else "default")
    code, lines = verdict(runner.run(suite), a.allow_extra_skips)
    for line in lines:
        say(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
