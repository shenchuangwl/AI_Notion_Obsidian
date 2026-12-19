"""Tests for .github/scripts/release.py.

Run from the repository root: python3 -I -B -m unittest discover -s .github/scripts/tests -v
Standard library and git only. Git runs with an isolated configuration and identity (GitHub runners have none), in
temporary repositories.
"""
import datetime as dt
import gzip
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))  # python3 -I does not add the script directory
import release  # noqa: E402

V = release.Version.parse
REPO = "owner/name"
SAMPLE = """# 变更记录

说明见[首页](README.md)。

## [未发布]

### 新增

- 新功能，见[指南](docs/guide.md#a)。

## [1.1.0] - 2026-02-01

### 修复

- 修了 `x`，见[说明](#notes)。

## [1.0.0] - 2026-01-01

首个版本。

### 变更（升级须知）

- 改了配置。

## 2025-12-01：按日期记录的旧条目

### 新增

- 旧内容。
"""
ENTRY = "### 新增\n\n- x\n"
# A relative link target outside code: "](" or href=/src= followed by something that is not an absolute URL.
RELATIVE_LINK = re.compile(r"\]\((?!<?https?://)[^)]|\b(?:href|src)=[\"'](?!https?://)|^ {0,3}\[[^\]]+\]:\s*(?!<?https?://)\S",
                           re.M)
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
}


def outside_code(markdown: str) -> str:
    return re.sub(r"`[^`]*`", "", markdown)


def git(cwd, *args, when=None):
    env = {**os.environ, **GIT_ENV}
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    return subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false",
                           "-c", "init.defaultBranch=main", *args],
                          cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


class VersionTests(unittest.TestCase):
    def test_valid_versions(self):
        v = V("1.2.3-rc.1")
        self.assertEqual((v.major, v.minor, v.patch, v.pre), (1, 2, 3, ("rc", "1")))
        self.assertEqual((str(v), v.tag, v.prerelease), ("1.2.3-rc.1", "v1.2.3-rc.1", True))
        self.assertFalse(V("10.20.30").prerelease)

    def test_invalid_versions(self):
        for bad in ("1.0", "1.0.0.0", "01.0.0", "1.00.0", "1.0.0-01", "1.0.0-", "1.0.0-a..b", "v1.0.0", " 1.0.0",
                    "1.0.0\n", "1.0.0+build.1", "1.0.0-rc.1+b", "1.0.٣", ""):
            with self.subTest(bad=bad), self.assertRaises(release.ReleaseError):
                V(bad)
        with self.assertRaisesRegex(release.ReleaseError, "构建元数据"):
            V("1.0.0+build")

    def test_tags_need_the_v_prefix(self):
        self.assertEqual(release.Version.from_tag("v1.0.0"), V("1.0.0"))
        for bad in ("1.0.0", "vv1.0.0", "v1.0.0;id", "v1.0.0\n"):
            with self.subTest(bad=bad), self.assertRaises(release.ReleaseError):
                release.Version.from_tag(bad)

    def test_precedence_follows_semver_11(self):
        ordered = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2",
                   "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "1.10.0", "2.0.0"]
        versions = [V(s) for s in ordered]
        self.assertEqual(sorted(reversed(versions)), versions)
        self.assertEqual(len({V("1.0.0"), V("1.0.0")}), 1)


class ChangelogTests(unittest.TestCase):
    def errors(self, text):
        with self.assertRaises(release.ReleaseError) as cm:
            release.parse_changelog(text)
        return str(cm.exception)

    def test_sections(self):
        cl = release.parse_changelog(SAMPLE)
        self.assertEqual([s.kind for s in cl.sections], ["unreleased", "release", "release", "other"])
        self.assertEqual(cl.unreleased.body, "### 新增\n\n- 新功能，见[指南](docs/guide.md#a)。")
        self.assertEqual([str(s.version) for s in cl.releases], ["1.1.0", "1.0.0"])
        self.assertEqual(cl.find(V("1.0.0")).date, dt.date(2026, 1, 1))
        self.assertTrue(cl.find(V("1.0.0")).body.startswith("首个版本。\n\n### 变更（升级须知）"))
        self.assertIsNone(cl.find(V("2.0.0")))
        self.assertEqual(cl.previous(V("1.1.0")).version, V("1.0.0"))
        self.assertEqual(cl.previous(V("1.2.0-rc.1")).version, V("1.1.0"))
        self.assertIsNone(cl.previous(V("1.0.0")))

    def test_the_file_as_it_is_today_is_valid(self):
        # Only dated entries, no "[未发布]" and no version yet: nothing to release, but valid.
        cl = release.parse_changelog("# 变更记录\n\n## 2026-11-29：旧条目\n\n### 新增\n\n- x\n")
        self.assertEqual((cl.unreleased, cl.releases), (None, []))
        self.assertEqual(cl.preview().heading, "2026-11-29：旧条目")

    def test_unreleased_placement(self):
        self.assertIn("只能有一个", self.errors(f"## [1.0.0] - 2026-01-01\n\n{ENTRY}\n## [未发布]\n"))
        self.assertIn("只能有一个", self.errors("## [未发布]\n\n## [Unreleased]\n"))
        release.parse_changelog(f"## 旧条目\n\n## [未发布]\n\n## [1.0.0] - 2026-01-01\n\n{ENTRY}")

    def test_version_headings(self):
        self.assertIn("应为「## [X.Y.Z] - YYYY-MM-DD」", self.errors("## [1.0.0]\n"))
        self.assertIn("应为「## [X.Y.Z] - YYYY-MM-DD」", self.errors("## [1.0.0] – 2026-01-01\n"))
        self.assertIn("不是有效的", self.errors("## [1.0.0] - 2026-02-30\n"))
        self.assertIn("不是语义化版本号", self.errors("## [1.0] - 2026-02-01\n"))
        self.assertIn("方括号", self.errors("## 1.2.0 - 2026-02-01\n"))
        self.assertIn("方括号", self.errors("## v1.2.0\n"))
        self.assertEqual(release.parse_changelog(f"##\t[1.0.0] - 2026-01-01\n\n###\t新增\n\n- x\n").releases[0].version,
                         V("1.0.0"))

    def test_order_and_duplicates(self):
        self.assertIn("从新到旧", self.errors(f"## [1.0.0] - 2026-01-01\n\n{ENTRY}\n## [1.1.0] - 2026-02-01\n\n{ENTRY}"))
        self.assertIn("重复", self.errors(f"## [1.0.0] - 2026-01-01\n\n{ENTRY}\n## [1.0.0] - 2026-01-01\n\n{ENTRY}"))

    def test_categories(self):
        self.assertIn("「### Bug fixes」不是已知的分类", self.errors("## [1.0.0] - 2026-01-01\n\n### Bug fixes\n\n- x\n"))
        self.assertIn("「### 杂项」", self.errors("## [未发布]\n\n### 杂项\n"))
        release.parse_changelog("## 旧条目\n\n### 随便写\n")  # dated entries are not checked
        release.parse_changelog("## [1.0.0] - 2026-01-01\n\n### 修正\n\n- x\n\n```\n### not a heading\n```\n\n#### 细节\n")
        release.parse_changelog(f"## [1.0.0] - 2026-01-01\n\n{ENTRY}\n## 2026-11-29：旧条目\n\n- x\n")

    def test_release_sections_need_categorised_entries(self):
        self.assertIn("没有分类标题", self.errors("## [1.0.1] - 2026-01-02\n\n- 修了点东西。\n"))
        self.assertIn("是空的", self.errors("## [1.0.1] - 2026-01-02\n\n## [1.0.0] - 2026-01-01\n\n" + ENTRY))
        self.assertIn("「### 新增」下面没有条目", self.errors("## [1.0.1] - 2026-01-02\n\n### 新增\n\n### 修复\n\n- x\n"))
        self.assertIn("是空的", self.errors("## [1.0.1] - 2026-01-02\n\n### 新增\n<!-- 在这里写 -->\n"))
        release.parse_changelog("## [未发布]\n\n### 新增\n\n### 修复\n")  # a template is fine until it is released

    def test_stray_heading_between_versions(self):
        text = f"## [未发布]\n\n## [1.1.0] - 2026-02-01\n\n{ENTRY}\n## 升级须知\n\n- 先备份。\n\n## [1.0.0] - 2026-01-01\n\n{ENTRY}"
        self.assertIn("「## 升级须知」夹在版本小节之间", self.errors(text))

    def test_code_fences(self):
        text = "## [未发布]\n\n```markdown\n## [bad heading\n```\n\n~~~~\n## nor this\n~~~\n## still code\n~~~~\n"
        cl = release.parse_changelog(text)
        self.assertEqual(len(cl.sections), 1)
        self.assertIn("## [bad heading", cl.unreleased.body)
        self.assertIn("没有闭合", self.errors(f"## [1.1.0] - 2026-02-01\n\n### 新增\n\n- 配置：\n  ```json\n  {{}}\n"))
        swallowed = f"## [1.1.0] - 2026-02-01\n\n### 新增\n\n- 示例：\n  ```\n  x\n\n## [1.0.0] - 2026-01-01\n\n{ENTRY}"
        self.assertIn("版本标题落在第 6 行开始的代码块里", self.errors(swallowed))
        # "```x```" is a code span, not a fence: the next version heading is still a heading.
        cl = release.parse_changelog(f"## [1.1.0] - 2026-02-01\n\n### 新增\n\n```x``` 现在支持了\n\n## [1.0.0] - 2026-01-01\n\n{ENTRY}")
        self.assertEqual(len(cl.releases), 2)

    def test_all_problems_are_reported_together(self):
        msg = self.errors(f"## [1.0] - 2026-01-01\n\n## [2.0.0] - 2026-13-01\n\n## [1.5.0] - 2026-01-01\n\n### x\n\n- y\n")
        self.assertEqual(msg.count("\n  - "), 3, msg)

    def test_trailing_link_definitions_are_not_part_of_the_last_section(self):
        text = f"## [1.0.0] - 2026-01-01\n\n{ENTRY}\n[未发布]: https://github.com/o/n/compare/v1.0.0...HEAD\n[1.0.0]: https://x/y\n"
        self.assertEqual(release.parse_changelog(text).find(V("1.0.0")).body, ENTRY.strip())

    def test_line_endings_and_bom(self):
        crlf = release.parse_changelog(SAMPLE.replace("\n", "\r\n"))
        self.assertEqual(crlf.find(V("1.0.0")).body, release.parse_changelog(SAMPLE).find(V("1.0.0")).body)
        self.assertEqual(len(release.parse_changelog("\ufeff" + SAMPLE.split("\n", 4)[4]).releases), 2)
        # U+2028 is not a Markdown line ending: no phantom heading.
        cl = release.parse_changelog(f"## [1.1.0] - 2026-02-01\n\n### 新增\n\n- x\u2028## [9.9.9] - 2026-01-01\n")
        self.assertEqual([str(s.version) for s in cl.releases], ["1.1.0"])

    def test_read_errors(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "bad.md").write_bytes(b"## [1.0.0] - 2026-01-01\n\n- \xff\n")
        for path in (tmp / "bad.md", tmp / "missing.md"):
            with self.subTest(path=path.name), self.assertRaisesRegex(release.ReleaseError, "读不了"):
                release.read_changelog(path)


class PinLinksTests(unittest.TestCase):
    def pin(self, md):
        return release.pin_links(md, REPO, "v1.0.0")

    def test_relative_links_are_pinned_to_the_tag(self):
        base = "https://github.com/owner/name/blob/v1.0.0"
        raw = "https://github.com/owner/name/raw/v1.0.0"
        self.assertEqual(self.pin("[a](docs/x.md#s)"), f"[a]({base}/docs/x.md#s)")
        self.assertEqual(self.pin("[a](./README.md)"), f"[a]({base}/README.md)")
        self.assertEqual(self.pin("[a](#anchor)"), f"[a]({base}/CHANGELOG.md#anchor)")
        self.assertEqual(self.pin("[`b.md`](b.md)"), f"[`b.md`]({base}/b.md)")
        self.assertEqual(self.pin("[a [b]](x.md)"), f"[a [b]]({base}/x.md)")
        self.assertEqual(self.pin('[a](x.md "title")'), f'[a]({base}/x.md "title")')
        self.assertEqual(self.pin("[a](<docs/a b.md>)"), f"[a](<{base}/docs/a b.md>)")
        self.assertEqual(self.pin("![i](img/p.png)"), f"![i]({raw}/img/p.png)")
        self.assertEqual(self.pin("[x](a.md) 和 [y](b.md)"), f"[x]({base}/a.md) 和 [y]({base}/b.md)")
        self.assertEqual(self.pin("[![截图](img/a.png)](https://example.com/x)"),
                         f"[![截图]({raw}/img/a.png)](https://example.com/x)")
        self.assertEqual(self.pin("[![截图](img/a.png)](docs/x.md)"), f"[![截图]({raw}/img/a.png)]({base}/docs/x.md)")

    def test_reference_definitions_and_html(self):
        base = "https://github.com/owner/name/blob/v1.0.0"
        self.assertEqual(self.pin("[dep]: docs/guide.md#dep-12"), f"[dep]: {base}/docs/guide.md#dep-12")
        self.assertEqual(self.pin('[dep]: <docs/a b.md> "t"'), f'[dep]: <{base}/docs/a b.md> "t"')
        self.assertEqual(self.pin('<a href="docs/x.md">x</a> <img src=\'img/a.png\'>'),
                         f'<a href="{base}/docs/x.md">x</a> <img src=\'https://github.com/owner/name/raw/v1.0.0/img/a.png\'>')

    def test_other_links_are_kept(self):
        for md in ("[a](https://example.com/x)", "[a](mailto:x@example.com)", "[a](//cdn.example/x)",
                   "[a](../outside.md)", "[a](/abs/path)", "`[a](x.md)`", "``[a](`x`.md)``", "[未发布]", "a](b.md)",
                   "\\[文字](链接.md)", '<a href="https://example.com">x</a>', "[x]: https://example.com"):
            with self.subTest(md=md):
                self.assertEqual(self.pin(md), md)

    def test_fenced_code_is_kept(self):
        out = self.pin("```\n[a](x.md)\n```\n[b](y.md)\n~~~\n[c](z.md)\n~~~").split("\n")
        self.assertEqual((out[1], out[5]), ("[a](x.md)", "[c](z.md)"))
        self.assertIn("/blob/v1.0.0/y.md", out[3])


class NotesTests(unittest.TestCase):
    def setUp(self):
        self.cl = release.parse_changelog(SAMPLE)

    def notes(self, version, **kw):
        return release.render_notes(self.cl, V(version), REPO, today=dt.date(2026, 3, 4), **kw)

    def test_release_notes(self):
        notes = self.notes("1.1.0")
        self.assertTrue(notes.startswith("发布日期：2026-02-01\n\n### 修复\n\n- 修了 `x`"), notes)
        self.assertIn("[说明](https://github.com/owner/name/blob/v1.1.0/CHANGELOG.md#notes)", notes)
        self.assertIn("(https://github.com/owner/name/compare/v1.0.0...v1.1.0)", notes)
        self.assertIn("`AI_Notion_Obsidian-v1.1.0.tar.gz`", notes)
        self.assertIn("sha256sum -c SHA256SUMS.txt", notes)
        self.assertIn("sha256sum -c --quiet <解压目录>/notion-obsidian/tools.sha256", notes)
        self.assertIn("`ls tools/*.py | wc -l`", notes)
        self.assertIn("/blob/v1.1.0/docs/deployment/deployment-guide.md#dep-12", notes)
        self.assertIn("`git fetch --tags && git checkout v1.1.0` 代替 §12 中的 `git pull`", notes)
        self.assertIn("https://github.com/owner/name/releases.atom", notes)
        self.assertNotRegex(outside_code(notes), RELATIVE_LINK)
        self.assertNotIn("\n\n\n", notes)
        self.assertTrue(notes.endswith("\n") and not notes.endswith("\n\n"))

    def test_first_release_links_to_its_commits(self):
        self.assertIn("(https://github.com/owner/name/commits/v1.0.0)", self.notes("1.0.0"))

    def test_missing_section(self):
        with self.assertRaisesRegex(release.ReleaseError, "没有 1.2.0 的小节.*把「## \\[未发布\\]」下的内容移到"):
            self.notes("1.2.0")
        legacy = release.parse_changelog("## 2026-11-29：旧条目\n\n### 新增\n\n- x\n")
        with self.assertRaisesRegex(release.ReleaseError, "把最上面按日期记录的条目改成「## \\[1.0.0\\] - YYYY-MM-DD」"):
            release.render_notes(legacy, V("1.0.0"), REPO)

    def test_prerelease_uses_unreleased(self):
        notes = self.notes("1.2.0-rc.1")
        self.assertTrue(notes.startswith("发布日期：2026-03-04（预发布）\n\n### 新增\n"), notes)
        self.assertIn("(https://github.com/owner/name/blob/v1.2.0-rc.1/docs/guide.md#a)", notes)
        self.assertIn("compare/v1.1.0...v1.2.0-rc.1", notes)
        own = release.parse_changelog(SAMPLE.replace("## [1.1.0]", f"## [1.2.0-rc.1] - 2026-03-01\n\n{ENTRY}\n## [1.1.0]"))
        self.assertTrue(release.render_notes(own, V("1.2.0-rc.1"), REPO).startswith("发布日期：2026-03-01\n\n### 新增"))
        template = release.parse_changelog(f"## [未发布]\n\n### 新增\n\n### 修复\n\n## [1.0.0] - 2026-01-01\n\n{ENTRY}")
        with self.assertRaisesRegex(release.ReleaseError, "不能作为 1.1.0-rc.1 的发布说明：是空的"):
            release.render_notes(template, V("1.1.0-rc.1"), REPO)

    def test_rehearsal_preview(self):
        notes = self.notes("1.2.0", rehearsal=True)
        self.assertTrue(notes.startswith("发布日期：2026-03-04（预演）\n\n> 预演（rehearsal）：正式发布 v1.2.0 现在会停在 check 一步："
                                         "CHANGELOG.md 没有 1.2.0 的小节"), notes)
        self.assertIn("下面预览的是「## [未发布]」一节。\n\n### 新增\n", notes)
        self.assertTrue(self.notes("1.1.0", rehearsal=True).startswith("发布日期：2026-02-01\n\n### 修复"))
        self.assertTrue(self.notes("1.2.0-rc.1", rehearsal=True).startswith("发布日期：2026-03-04（预发布）\n\n### 新增"))
        legacy = release.parse_changelog("## 2026-11-29：旧条目\n\n### 新增\n\n- [x](docs/x.md)\n")
        notes = release.render_notes(legacy, V("1.0.0"), REPO, rehearsal=True)
        self.assertIn("下面预览的是「## 2026-11-29：旧条目」一节", notes)
        self.assertIn("(https://github.com/owner/name/blob/v1.0.0/docs/x.md)", notes)
        empty = release.render_notes(release.parse_changelog("# t\n"), V("1.0.0"), REPO, rehearsal=True)
        self.assertIn("没有可预览的内容", empty)
        self.assertNotIn("\n\n\n", empty)

    def test_github_size_limit(self):
        with mock.patch.object(release, "NOTES_LIMIT", 100), self.assertRaisesRegex(release.ReleaseError, "上限"):
            self.notes("1.1.0")


class BuildTests(unittest.TestCase):
    """build() on a throw-away repository."""

    @classmethod
    def setUpClass(cls):
        cls.env = mock.patch.dict(os.environ, GIT_ENV)
        cls.env.start()
        cls.tmp = Path(tempfile.mkdtemp())
        cls.repo = cls.tmp / "repo"
        files = {
            "README.md": "# demo\n",
            "CHANGELOG.md": "# 变更记录\n",
            "docs/guide.md": "guide v1\n",
            "notion-obsidian/tools/refresh.py": "print('refresh')\n",
            "notion-obsidian/tools/site_config.py": "X = 1\n",
            "notion-obsidian/tools/tests/test_x.py": "pass\n",
            "notion-obsidian/deploy/unit.timer": "[Timer]\n",
            "notion-migration/nmig/client.py": "pass\n",
            "scripts/run.sh": "#!/bin/sh\necho hi\n",
            "中文 目录/说明.md": "中文\n",
            ".gitignore": "ignored/\n*.env\n",
        }
        for name, text in files.items():
            p = cls.repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        os.chmod(cls.repo / "scripts/run.sh", 0o755)
        git(cls.repo, "init", "-q")
        git(cls.repo, "add", "-A")
        git(cls.repo, "commit", "-qm", "first", when="2026-01-02T03:04:05+00:00")
        cls.first = git(cls.repo, "rev-parse", "HEAD").strip()
        (cls.repo / "docs/guide.md").write_text("guide v2\n", encoding="utf-8")
        git(cls.repo, "commit", "-qam", "second", when="2026-02-03T04:05:06+00:00")
        cls.second = git(cls.repo, "rev-parse", "HEAD").strip()
        # Working-tree noise and settings that must never reach a bundle or change its bytes.
        git(cls.repo, "config", "core.autocrlf", "true")
        git(cls.repo, "config", "tar.tar.gz.command", "gzip -cn -1")
        (cls.repo / "docs/guide.md").write_text("uncommitted edit\n", encoding="utf-8")
        (cls.repo / "untracked.txt").write_text("x\n", encoding="utf-8")
        (cls.repo / "ignored").mkdir()
        (cls.repo / "ignored/state.db").write_text("x\n", encoding="utf-8")
        (cls.repo / "secret.env").write_text("TOKEN=x\n", encoding="utf-8")
        cls.out = cls.tmp / "dist"
        cls.paths = release.build(V("1.2.3"), "HEAD", cls.out, cls.repo)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)
        cls.env.stop()

    def members(self, path):
        with tarfile.open(path) as t:
            return {m.name: (m.mode, m.mtime, t.extractfile(m).read() if m.isfile() else None, m.type)
                    for m in t.getmembers()}

    def test_outputs(self):
        self.assertEqual([p.name for p in self.paths], ["AI_Notion_Obsidian-v1.2.3.tar.gz", "SHA256SUMS.txt"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), sorted(p.name for p in self.paths))
        digest = hashlib.sha256(self.paths[0].read_bytes()).hexdigest()
        self.assertEqual(self.paths[1].read_text(encoding="utf-8"), f"{digest}  AI_Notion_Obsidian-v1.2.3.tar.gz\n")

    def test_tarball_holds_exactly_the_committed_files(self):
        p = "AI_Notion_Obsidian-v1.2.3/"
        members = self.members(self.paths[0])
        self.assertTrue(all(name.startswith(p) or name == p.rstrip("/") for name in members))
        files = {k[len(p):]: v for k, v in members.items() if v[3] == tarfile.REGTYPE}
        self.assertEqual(set(files), {".gitignore", "CHANGELOG.md", "README.md", "docs/guide.md",
                                      "notion-obsidian/tools/refresh.py", "notion-obsidian/tools/site_config.py",
                                      "notion-obsidian/tools/tests/test_x.py", "notion-obsidian/deploy/unit.timer",
                                      "notion-migration/nmig/client.py", "scripts/run.sh", "中文 目录/说明.md",
                                      "VERSION", "notion-obsidian/tools.sha256"})
        self.assertEqual(files["docs/guide.md"][2], b"guide v2\n")  # committed, LF, not the working tree
        self.assertEqual(files["VERSION"][2], b"1.2.3\n")
        self.assertEqual(files["scripts/run.sh"][0], 0o755)
        self.assertEqual({v[0] for k, v in files.items() if k != "scripts/run.sh"}, {0o644})
        commit_time = int(dt.datetime(2026, 2, 3, 4, 5, 6, tzinfo=dt.timezone.utc).timestamp())
        self.assertEqual({v[1] for v in members.values()}, {commit_time})

    def test_tools_manifest_is_relative_to_work(self):
        files = {k.split("/", 1)[1]: v[2] for k, v in self.members(self.paths[0]).items() if v[2] is not None}
        manifest = files["notion-obsidian/tools.sha256"]
        lines = manifest.decode().splitlines()
        self.assertEqual([ln.split("  ", 1)[1] for ln in lines], ["tools/refresh.py", "tools/site_config.py"])
        for line in lines:
            digest, rel = line.split("  ", 1)
            self.assertEqual(hashlib.sha256(files[f"notion-obsidian/{rel}"]).hexdigest(), digest)
        if shutil.which("sha256sum"):  # the commands the release notes give deployers
            work = self.tmp / "work"
            (work / "tools").mkdir(parents=True)
            for rel in ("tools/refresh.py", "tools/site_config.py"):
                (work / rel).write_bytes(files[f"notion-obsidian/{rel}"])
            (self.tmp / "tools.sha256").write_bytes(manifest)
            check = ["sha256sum", "-c", "--quiet", str(self.tmp / "tools.sha256")]
            ok = subprocess.run(check, cwd=work, capture_output=True)
            self.assertEqual((ok.returncode, ok.stdout), (0, b""))
            self.assertEqual(len(list((work / "tools").glob("*.py"))), len(lines))
            (work / "tools/refresh.py").write_text("changed\n", encoding="utf-8")
            self.assertNotEqual(subprocess.run(check, cwd=work, capture_output=True).returncode, 0)

    def test_reproducible_and_gzip_pinned(self):
        again = release.build(V("1.2.3"), "HEAD", self.tmp / "dist2", self.repo)
        for a, b in zip(self.paths, again):
            self.assertEqual(a.read_bytes(), b.read_bytes(), a.name)
        git(self.repo, "config", "--unset", "tar.tar.gz.command")
        plain = release.build(V("1.2.3"), "HEAD", self.tmp / "dist3", self.repo)
        git(self.repo, "config", "tar.tar.gz.command", "gzip -cn -1")
        self.assertEqual(plain[0].read_bytes(), self.paths[0].read_bytes())

    def test_commit_id_recorded(self):
        raw = gzip.decompress(self.paths[0].read_bytes())
        r = subprocess.run(["git", "get-tar-commit-id"], input=raw, capture_output=True, check=True)
        self.assertEqual(r.stdout.decode().strip(), self.second)

    def test_older_ref(self):
        paths = release.build(V("1.0.0"), self.first, self.tmp / "dist-old", self.repo)
        files = {k: v[2] for k, v in self.members(paths[0]).items()}
        self.assertEqual(files["AI_Notion_Obsidian-v1.0.0/docs/guide.md"], b"guide v1\n")
        self.assertEqual(files["AI_Notion_Obsidian-v1.0.0/VERSION"], b"1.0.0\n")

    def test_relative_output_dir_is_resolved_against_the_cwd(self):
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            paths = release.build(V("1.2.3"), "HEAD", Path("rel-out"), self.repo)
        finally:
            os.chdir(cwd)
        self.assertEqual(paths[0], (self.tmp / "rel-out/AI_Notion_Obsidian-v1.2.3.tar.gz").resolve())
        self.assertFalse((self.repo / "rel-out").exists())

    def test_bad_ref(self):
        with self.assertRaisesRegex(release.ReleaseError, "git rev-parse"):
            release.build(V("1.0.0"), "no-such-ref", self.tmp / "dist-bad", self.repo)

    def make_repo(self, name, setup):
        repo = self.tmp / name
        repo.mkdir()
        setup(repo)
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "c")
        return repo

    def test_generated_names_must_not_be_tracked(self):
        repo = self.make_repo("clash", lambda r: (r / "VERSION").write_text("0\n", encoding="utf-8"))
        with self.assertRaisesRegex(release.ReleaseError, "VERSION"):
            release.build(V("1.0.0"), "HEAD", self.tmp / "dist-clash", repo)

    def test_symlinks_are_refused(self):
        def setup(r):
            (r / "a").write_text("a\n", encoding="utf-8")
            os.symlink("a", r / "b")
        repo = self.make_repo("link", setup)
        with self.assertRaisesRegex(release.ReleaseError, "符号链接"):
            release.build(V("1.0.0"), "HEAD", self.tmp / "dist-link", repo)

    def test_export_attributes_are_detected(self):
        def setup(r):
            (r / "a.txt").write_text("$Format:%H$\n", encoding="utf-8")
            (r / "b.txt").write_text("b\n", encoding="utf-8")
            (r / ".gitattributes").write_text("a.txt export-subst\nb.txt export-ignore\n", encoding="utf-8")
        repo = self.make_repo("attrs", setup)
        with self.assertRaisesRegex(release.ReleaseError, "git archive 的结果与提交不一致.*a.txt, b.txt"):
            release.build(V("1.0.0"), "HEAD", self.tmp / "dist-attrs", repo)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.changelog = self.tmp / "CHANGELOG.md"
        self.changelog.write_text(SAMPLE, encoding="utf-8")
        git(self.tmp, "init", "-q")
        git(self.tmp, "add", "-A")
        git(self.tmp, "commit", "-qm", "c")

    def run_main(self, *argv, actions=False):
        out, err = io.StringIO(), io.StringIO()
        env = {"GITHUB_ACTIONS": "true"} if actions else {}
        with mock.patch.dict(os.environ, env), mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            if not actions:
                os.environ.pop("GITHUB_ACTIONS", None)
            code = release.main(["--changelog", str(self.changelog), "--repo-dir", str(self.tmp), *argv])
        return code, out.getvalue(), err.getvalue()

    def outputs(self, *argv):
        target = self.tmp / "out"
        target.unlink(missing_ok=True)
        code, out, _ = self.run_main("check", *argv, "--github-output", str(target))
        return code, dict(line.split("=", 1) for line in target.read_text(encoding="utf-8").splitlines()), out

    def test_check(self):
        code, out, _ = self.run_main("check")
        self.assertEqual(code, 0)
        self.assertIn("2 个版本小节，最新 1.1.0", out)
        self.changelog.write_text("# 变更记录\n", encoding="utf-8")
        self.assertIn("还没有版本小节（no version sections yet）", self.run_main("check")[1])

    def test_check_tag_outputs(self):
        self.assertEqual(self.outputs("--tag", "v1.1.0")[:2], (0, {
            "tag": "v1.1.0", "version": "1.1.0", "prerelease": "false", "notes_ready": "true"}))
        code, out, _ = self.outputs("--tag", "v1.2.0-rc.1")
        self.assertEqual((code, out["prerelease"], out["notes_ready"]), (0, "true", "true"))

    def test_check_tag_without_notes(self):
        code, _, err = self.run_main("check", "--tag", "v1.2.0")
        self.assertEqual(code, 1)
        self.assertIn("没有 1.2.0 的小节", err)
        code, outputs, out = self.outputs("--tag", "v1.2.0", "--rehearsal")
        self.assertEqual((code, outputs["notes_ready"]), (0, "false"))
        self.assertIn("正式发布 v1.2.0 现在会停在这一步", out)
        self.assertEqual(self.run_main("check", "--tag", "1.1.0")[0], 1)

    def test_annotations_on_github_actions(self):
        code, out, _ = self.run_main("check", "--tag", "v9.9.9", actions=True)
        self.assertEqual(code, 1)
        self.assertTrue(out.splitlines()[-1].startswith("::error title=release.py check::CHANGELOG.md 没有 9.9.9"))
        self.assertEqual(len([ln for ln in out.splitlines() if ln.startswith("::error")]), 1)
        _, out, _ = self.run_main("check", "--tag", "v9.9.9", "--rehearsal", actions=True)
        self.assertIn("::warning title=release.py check::正式发布 v9.9.9", out)

    def test_notes_and_build(self):
        target = self.tmp / "notes.md"
        self.assertEqual(self.run_main("notes", "v1.1.0", "--repo", "a/b", "--output", str(target))[0], 0)
        self.assertIn("https://github.com/a/b/compare/v1.0.0...v1.1.0", target.read_text(encoding="utf-8"))
        self.assertEqual(self.run_main("notes", "v1.1.0", "--repo", "not a repo")[0], 1)
        code, _, err = self.run_main("notes", "v1.1.0", "--output", str(self.tmp / "missing-dir/notes.md"))
        self.assertEqual(code, 1)
        self.assertIn("✗", err)
        code, out, _ = self.run_main("build", "v1.1.0", "--output-dir", str(self.tmp / "dist"))
        self.assertEqual(code, 0)
        self.assertIn("AI_Notion_Obsidian-v1.1.0.tar.gz", out)

    def test_unreadable_changelog(self):
        self.changelog.write_bytes(b"\xff\xfe## x")
        code, _, err = self.run_main("check")
        self.assertEqual(code, 1)
        self.assertIn("读不了", err)


class RepositoryChangelogTests(unittest.TestCase):
    """The real CHANGELOG.md stays valid and gives release notes without broken relative links."""

    def test_repository_changelog(self):
        cl = release.read_changelog(ROOT / "CHANGELOG.md")
        for section in cl.releases:
            with self.subTest(version=str(section.version)):
                notes = release.render_notes(cl, section.version, release.DEFAULT_REPO)
                self.assertNotRegex(outside_code(notes), RELATIVE_LINK)
        newest = max((s.version for s in cl.releases), default=V("0.0.0"))
        preview = release.render_notes(cl, V(f"{newest.major + 1}.0.0"), release.DEFAULT_REPO, rehearsal=True)
        self.assertNotRegex(outside_code(preview), RELATIVE_LINK)


if __name__ == "__main__":
    unittest.main()
