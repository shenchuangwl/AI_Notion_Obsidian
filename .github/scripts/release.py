#!/usr/bin/env python3
"""Release tooling for GitHub Releases: CHANGELOG checks, release notes and the release bundle.

Run `python3 -I -B .github/scripts/release.py --help` for the release procedure.

Versions are Git tags vMAJOR.MINOR.PATCH (Semantic Versioning 2.0.0; a pre-release suffix such as v1.1.0-rc.1 is
allowed, build metadata is not). CHANGELOG.md (Keep a Changelog) is the only source of release notes: version X.Y.Z
is described by its "## [X.Y.Z] - YYYY-MM-DD" section, which must sort its items under "### <category>" headings.
"## [未发布]" (at most one, above every version) collects changes not released yet; a pre-release without a section
of its own uses it. Free "## " headings are allowed above it and below the last version, i.e. the dated entries
written before versions existed; they never become release notes, except as a labelled rehearsal preview.

  check  validate CHANGELOG.md; with --tag also the tag and its notes, and write tag / version / prerelease /
         notes_ready for the release workflow (--github-output "$GITHUB_OUTPUT")
  notes  the release body for a tag: its CHANGELOG section with relative links pinned to the tag, then a footer
         (download and checksum, upgrade, checking a deployed WORK, notifications, full changelog)
  build  dist/AI_Notion_Obsidian-vX.Y.Z.tar.gz, a `git archive` of the commit plus VERSION and the WORK-relative
         checksum list notion-obsidian/tools.sha256 (tools/*.py), and dist/SHA256SUMS.txt

Standard library and git (2.39 or newer, for git archive --add-virtual-file) only; Python 3.10+.
"""
from __future__ import annotations

import argparse
import datetime as dt
import functools
import hashlib
import io
import os
import posixpath
import re
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = ROOT / "CHANGELOG.md"
PROJECT = "AI_Notion_Obsidian"
DEFAULT_REPO = "shenchuangwl/AI_Notion_Obsidian"
UNRELEASED = "未发布"
# "### " headings allowed in a version section and in "## [未发布]": Keep a Changelog's categories in Chinese, the
# ones this project and the reference project use, and 优化 (improvements). Text may follow, e.g. "### 变更（升级须知）".
CATEGORIES = ("新增", "优化", "变更", "弃用", "移除", "修复", "修正", "安全", "兼容性", "已知限制", "验证", "说明", "其他")
NOTES_LIMIT = 125_000  # GitHub refuses release bodies longer than this (characters)
WORK_DIR = "notion-obsidian"  # the repository directory that becomes WORK in a deployment
TOOLS_MANIFEST = f"{WORK_DIR}/tools.sha256"  # sha256sum list of tools/*.py, relative to WORK
GENERATED = ("VERSION", TOOLS_MANIFEST)  # files the bundle adds to the tracked files
CHECKSUMS = "SHA256SUMS.txt"

_IDENT = r"(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER_RE = re.compile(rf"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-({_IDENT}(?:\.{_IDENT})*))?", re.ASCII)
HEADING_RE = re.compile(r"(#{2,3})[ \t]+(.*?)[ \t#]*")
ANY_HEADING_RE = re.compile(r" {0,3}#{1,6}(?:[ \t]|$)")
VERSION_HEADING_RE = re.compile(r"\[([^\]]+)\] - (\d{4}-\d{2}-\d{2})", re.ASCII)
UNRELEASED_HEADING_RE = re.compile(r"\[(未发布|Unreleased)\]")
BARE_VERSION_RE = re.compile(r"v?\d+\.\d+\.\d+", re.ASCII)
FENCE_RE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
LINK_DEF_RE = re.compile(r"( {0,3}\[[^\]]+\]:[ \t]*)(<[^<>\n]*>|\S+)(.*)")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
INLINE_LINK_RE = re.compile(r"(?<!\\)(!?\[(?:[^\[\]\\]|\\.|\[[^\[\]]*\])*\])\((\s*)(<[^<>\n]*>|[^\s()<>]+)")
HTML_ATTR_RE = re.compile(r"""(\b(?:href|src)=)(["'])(.*?)\2""", re.I)


class ReleaseError(Exception):
    """A problem the maintainer has to fix; the message is shown as is."""


@functools.total_ordering
@dataclass(frozen=True)
class Version:
    major: int
    minor: int
    patch: int
    pre: tuple[str, ...] = ()

    @classmethod
    def parse(cls, text: str) -> "Version":
        m = SEMVER_RE.fullmatch(text)
        if not m:
            hint = "，不支持构建元数据 +…" if "+" in text else ""
            raise ReleaseError(f"「{text}」不是语义化版本号{hint}：应为 X.Y.Z 或 X.Y.Z-预发布标识，例如 1.2.0、1.2.0-rc.1"
                               f"（not a semantic version）")
        return cls(int(m[1]), int(m[2]), int(m[3]), tuple(m[4].split(".")) if m[4] else ())

    @classmethod
    def from_tag(cls, tag: str) -> "Version":
        if not tag.startswith("v"):
            raise ReleaseError(f"标签「{tag}」应以 v 开头，例如 v1.2.0（a tag is v + version）")
        return cls.parse(tag[1:])

    def __str__(self) -> str:
        core = f"{self.major}.{self.minor}.{self.patch}"
        return core + ("-" + ".".join(self.pre) if self.pre else "")

    @property
    def tag(self) -> str:
        return f"v{self}"

    @property
    def prerelease(self) -> bool:
        return bool(self.pre)

    def _key(self):
        # SemVer 2.0.0 section 11: a pre-release sorts before its release; numeric identifiers compare numerically
        # and before alphanumeric ones; a longer identifier list wins when all earlier identifiers are equal.
        pre = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in self.pre)
        return (self.major, self.minor, self.patch, 0 if self.pre else 1, pre)

    def __lt__(self, other: "Version") -> bool:
        return self._key() < other._key()


@dataclass
class Section:
    heading: str             # text after "## "
    line: int                # 1-based line number of the heading
    kind: str                # "unreleased", "release" or "other"
    version: Version | None  # set for "release"
    date: dt.date | None     # set for "release"
    body: str                # Markdown up to the next "## " heading, surrounding blank lines removed


@dataclass
class Changelog:
    sections: list[Section]

    @property
    def unreleased(self) -> Section | None:
        return next((s for s in self.sections if s.kind == "unreleased"), None)

    @property
    def releases(self) -> list[Section]:
        return [s for s in self.sections if s.kind == "release"]

    def find(self, version: Version) -> Section | None:
        return next((s for s in self.releases if s.version == version), None)

    def previous(self, version: Version) -> Section | None:
        """The newest released section older than version (for the compare link)."""
        older = [s for s in self.releases if s.version < version]
        return max(older, key=lambda s: s.version) if older else None

    def preview(self) -> Section | None:
        """For a rehearsal of a version without a section: the first section with content that is not a release
        ("## [未发布]", or the newest dated entry written before versions existed)."""
        return next((s for s in self.sections if s.kind != "release" and content_lines(s.body)), None)


def _lines(text: str) -> list[str]:
    # Only CR, LF and CRLF end a line in Markdown (str.splitlines would also split at U+2028, \x0c, ...).
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _fences(lines: list[str]) -> tuple[list[int | None], int | None]:
    """For each line the 1-based line number of the fenced code block it belongs to (fence lines included), or None;
    plus the start of a block that is still open at the end."""
    owner: list[int | None] = []
    fence, start = None, None
    for n, line in enumerate(lines, 1):
        m = FENCE_RE.match(line)
        if fence is None:
            # A backtick fence's info string cannot contain backticks ("```x``` ..." is a code span).
            if m and not (m[1][0] == "`" and "`" in m[2]):
                fence, start = m[1], n
            owner.append(start if fence else None)
        else:
            owner.append(start)
            if m and m[1][0] == fence[0] and len(m[1]) >= len(fence) and not m[2].strip():
                fence, start = None, None  # a closing fence has no info string
    return owner, start


def content_lines(body: str) -> list[str]:
    """Lines that carry content: not blank, not a heading, not a link definition, not inside an HTML comment."""
    return [line for line in _lines(COMMENT_RE.sub("", body))
            if line.strip() and not ANY_HEADING_RE.match(line) and not LINK_DEF_RE.fullmatch(line)]


def notes_problems(body: str) -> list[str]:
    """Why a section cannot be release notes: no content, no "### <category>", or a category without items."""
    if not content_lines(body):
        return ["是空的，没有可写进发布说明的条目（no entries）"]
    lines = _lines(body)
    owner, _ = _fences(lines)
    cats = [i for i, line in enumerate(lines)
            if owner[i] is None and (h := HEADING_RE.fullmatch(line)) and len(h[1]) == 3]
    if not cats:
        return [f"没有分类标题：条目要写在 {' / '.join(CATEGORIES[:6])} 等「### 分类」下面（no ### category）"]
    problems = []
    for k, i in enumerate(cats):
        nxt = cats[k + 1] if k + 1 < len(cats) else len(lines)
        if not content_lines("\n".join(lines[i + 1:nxt])):
            problems.append(f"「{lines[i].strip()}」下面没有条目（empty category）")
    return problems


def _trim(lines: list[str]) -> str:
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def parse_changelog(text: str) -> Changelog:
    """Split CHANGELOG.md into "## " sections and validate them; every problem is reported at once."""
    lines = _lines(text[1:] if text.startswith("\ufeff") else text)
    owner, unclosed = _fences(lines)
    errors: list[str] = []
    if unclosed is not None:
        errors.append(f"第 {unclosed} 行开始的代码块没有闭合（unclosed code block）")
    heads = []  # (index, level, title)
    for i, line in enumerate(lines):
        h = HEADING_RE.fullmatch(line)
        if h and owner[i] is None:
            heads.append((i, len(h[1]), h[2]))
        elif h and len(h[1]) == 2 and (VERSION_HEADING_RE.fullmatch(h[2]) or UNRELEASED_HEADING_RE.fullmatch(h[2])):
            errors.append(f"第 {i + 1} 行的版本标题落在第 {owner[i]} 行开始的代码块里：代码块是不是没有闭合？"
                          "（version heading inside a code block）")
    sections: list[Section] = []
    tops = [(i, title) for i, level, title in heads if level == 2]
    for n, (i, title) in enumerate(tops):
        end = tops[n + 1][0] if n + 1 < len(tops) else len(lines)
        body = lines[i + 1:end]
        if n + 1 == len(tops):  # link reference definitions at the end of the file belong to no section
            while body and (not body[-1].strip() or LINK_DEF_RE.fullmatch(body[-1])):
                body.pop()
        where = f"第 {i + 1} 行"
        kind, version, date = "other", None, None
        if UNRELEASED_HEADING_RE.fullmatch(title):
            kind = "unreleased"
            if any(s.kind != "other" for s in sections):
                errors.append(f"{where}：「## [{UNRELEASED}]」只能有一个，而且要在所有版本小节之上（once, above all versions）")
        elif title.startswith("["):
            vm = VERSION_HEADING_RE.fullmatch(title)
            if not vm:
                errors.append(f"{where}：版本标题「## {title}」应为「## [X.Y.Z] - YYYY-MM-DD」或「## [{UNRELEASED}]」"
                              "（bad version heading）")
                continue
            try:
                version = Version.parse(vm[1])
                date = dt.date.fromisoformat(vm[2])
            except ReleaseError as e:
                errors.append(f"{where}：{e}")
                continue
            except ValueError:
                errors.append(f"{where}：日期「{vm[2]}」不是有效的 YYYY-MM-DD（invalid date）")
                continue
            kind = "release"
        elif BARE_VERSION_RE.match(title):
            errors.append(f"{where}：版本标题「## {title}」要写成「## [X.Y.Z] - YYYY-MM-DD」，版本号放在方括号里"
                          "（brackets required）")
            continue
        if kind != "other":
            for j, level, sub in heads:
                if level == 3 and i < j < end and not sub.startswith(CATEGORIES):
                    errors.append(f"第 {j + 1} 行：「### {sub}」不是已知的分类，请用 {' / '.join(CATEGORIES)} 之一开头"
                                  "（unknown category）")
        section = Section(title, i + 1, kind, version, date, _trim(body))
        if kind == "release":
            errors += [f"{where}：「## {title}」{p}" for p in notes_problems(section.body)]
        sections.append(section)
    releases = [s for s in sections if s.kind == "release"]
    seen: dict[Version, int] = {}
    for s in releases:
        if s.version in seen:
            errors.append(f"第 {s.line} 行：版本 {s.version} 重复，第 {seen[s.version]} 行已有（duplicate）")
        seen.setdefault(s.version, s.line)
    for a, b in zip(releases, releases[1:]):
        if not a.version > b.version:
            errors.append(f"第 {b.line} 行：版本要从新到旧排列，{b.version} 不应排在 {a.version} 之后（newest first）")
    last_release = max((k for k, s in enumerate(sections) if s.kind == "release"), default=-1)
    first_versioned = min((k for k, s in enumerate(sections) if s.kind != "other"), default=len(sections))
    for k, s in enumerate(sections):
        if s.kind == "other" and first_versioned < k < last_release:
            errors.append(f"第 {s.line} 行：「## {s.heading}」夹在版本小节之间，不会出现在任何发布说明里；"
                          "是不是应该写成「### …」？（stray ## heading between versions）")
    if errors:
        raise ReleaseError("CHANGELOG.md 有问题（CHANGELOG.md is invalid）：\n" + "\n".join(f"  - {e}" for e in errors))
    return Changelog(sections)


def read_changelog(path: Path = CHANGELOG) -> Changelog:
    try:
        return parse_changelog(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise ReleaseError(f"读不了 {path}（cannot read）：{e}") from None


def notes_section(changelog: Changelog, version: Version) -> Section:
    """The section that describes a release of version; raise when there is none or it cannot be notes."""
    section = changelog.find(version)
    if section is None and version.prerelease and changelog.unreleased is not None:
        section = changelog.unreleased
    if section is None:
        if changelog.unreleased is None and any(s.kind == "other" for s in changelog.sections):
            how = (f"在发版 PR 里把最上面按日期记录的条目改成「## [{version}] - YYYY-MM-DD」（原标题改为正文第一行），"
                   f"上面加一个空的「## [{UNRELEASED}]」")
        else:
            how = f"在发版 PR 里把「## [{UNRELEASED}]」下的内容移到「## [{version}] - YYYY-MM-DD」下"
        raise ReleaseError(f"CHANGELOG.md 没有 {version} 的小节（no CHANGELOG section for {version}）：{how}")
    problems = notes_problems(section.body)
    if problems:
        raise ReleaseError(f"CHANGELOG.md 第 {section.line} 行「## {section.heading}」不能作为 {version} 的发布说明："
                           + "；".join(problems))
    return section


# ---------------------------------------------------------------------------------------------------- notes

def _code_split(line: str) -> list[tuple[bool, str]]:
    """Split one line into (is_code_span, text) parts (CommonMark: a run of n backticks is closed by the next run of
    exactly n backticks; an unmatched run is literal text)."""
    parts: list[tuple[bool, str]] = []
    start = i = 0
    while i < len(line):
        if line[i] != "`":
            i += 1
            continue
        j = i
        while j < len(line) and line[j] == "`":
            j += 1
        k, close = j, -1
        while k < len(line):
            k = line.find("`" * (j - i), k)
            if k < 0:
                break
            e = k
            while e < len(line) and line[e] == "`":
                e += 1
            if e - k == j - i:
                close = e
                break
            k = e
        if close < 0:
            i = j
            continue
        parts += [(False, line[start:i]), (True, line[i:close])]
        start = i = close
    parts.append((False, line[start:]))
    return parts


def _pin(target: str, repo: str, ref: str, image: bool) -> str:
    inner = target[1:-1] if target.startswith("<") and target.endswith(">") else target
    if not inner or SCHEME_RE.match(inner) or inner.startswith("//"):
        return target
    path, hash_, fragment = inner.partition("#")
    if path:
        path = posixpath.normpath(path)
        if path == ".." or path.startswith(("../", "/")):
            return target
    else:
        path = "CHANGELOG.md"  # a bare "#anchor" points into the changelog itself
    url = f"https://github.com/{repo}/{'raw' if image else 'blob'}/{ref}/{path}{hash_}{fragment}"
    return f"<{url}>" if target.startswith("<") else url


def _pin_inline(text: str, repo: str, ref: str) -> str:
    def repl(m: re.Match) -> str:
        opener = 2 if m[1].startswith("!") else 1
        label = m[1][:opener] + _pin_inline(m[1][opener:-1], repo, ref) + "]"  # e.g. "[![img](a.png)](url)"
        return f"{label}({m[2]}{_pin(m[3], repo, ref, m[1].startswith('!'))}"
    return INLINE_LINK_RE.sub(repl, text)


def pin_links(markdown: str, repo: str, ref: str) -> str:
    """Pin relative link targets to https://github.com/<repo>/blob/<ref>/<path> (raw/ for images).

    A release page is not the repository root, so "docs/x.md" would point nowhere. Handled: inline links and images
    (also an image inside a link), reference definitions "[x]: path" in the section, and href/src attributes of raw
    HTML. Fenced code, code spans, absolute URLs and paths that leave the repository are kept as they are."""
    lines = markdown.split("\n")
    owner, _ = _fences(lines)
    out = []
    for line, fenced in zip(lines, owner):
        if fenced is not None:
            out.append(line)
            continue
        d = LINK_DEF_RE.fullmatch(line)
        if d:
            out.append(f"{d[1]}{_pin(d[2], repo, ref, False)}{d[3]}")
            continue
        spans: list[str] = []
        pieces: list[str] = []
        for is_code, text in _code_split(line):  # code spans become placeholders: "[`a.md`](a.md)" stays one link
            if is_code:
                pieces.append(f"\0{len(spans)}\0")
                spans.append(text)
            else:
                pieces.append(text)
        masked = _pin_inline("".join(pieces), repo, ref)
        masked = HTML_ATTR_RE.sub(
            lambda m: f"{m[1]}{m[2]}{_pin(m[3], repo, ref, m[1].lower().startswith('src'))}{m[2]}", masked)
        out.append(re.sub(r"\0(\d+)\0", lambda m: spans[int(m[1])], masked))
    return "\n".join(out)


def tarball_name(version: Version) -> str:
    return f"{PROJECT}-{version.tag}.tar.gz"


def render_notes(changelog: Changelog, version: Version, repo: str, rehearsal: bool = False,
                 today: dt.date | None = None) -> str:
    """The GitHub Release body for version. A rehearsal of a version without usable notes shows a labelled preview."""
    tag = version.tag
    today = today or dt.datetime.now(dt.timezone.utc).date()
    try:
        section = notes_section(changelog, version)
        banner = ""
    except ReleaseError as e:
        if not rehearsal:
            raise
        section = changelog.preview()
        source = f"下面预览的是「## {section.heading}」一节" if section else "没有可预览的内容"
        banner = f"> 预演（rehearsal）：正式发布 {tag} 现在会停在 check 一步：{e}。{source}。"
    if banner:
        head = f"发布日期：{today.isoformat()}（预演）"
    elif section.kind == "release":
        head = f"发布日期：{section.date.isoformat()}"
    else:
        head = f"发布日期：{today.isoformat()}（预发布）"
    body = pin_links(section.body, repo, tag) if section is not None else ""
    blob = f"https://github.com/{repo}/blob/{tag}"
    prev = changelog.previous(version)
    if prev is not None:
        compare = f"[{prev.version.tag}...{tag}](https://github.com/{repo}/compare/{prev.version.tag}...{tag})"
    else:
        compare = f"[{tag} 及之前的全部提交](https://github.com/{repo}/commits/{tag})"
    tarball = tarball_name(version)
    footer = "\n".join([
        "---",
        "",
        f"- **下载**：`{tarball}` 是本版本的源码包，内容与标签 `{tag}` 相同，另含 `VERSION` 和 `{TOOLS_MANIFEST}`；"
        f"与 `{CHECKSUMS}` 放在同一目录，运行 `sha256sum -c {CHECKSUMS}` 校验。GitHub 自动附带的 Source code 压缩包"
        "不含这两个文件，也不保证哈希固定。",
        f"- **升级**：先读本版的「兼容性」「已知限制」，再按[部署指南 §12]({blob}/docs/deployment/deployment-guide.md#dep-12)"
        "操作（`tools/` 与 `state/export.db` 一起部署、一起回退）。用仓库克隆升级时，用 "
        f"`git fetch --tags && git checkout {tag}` 代替 §12 中的 `git pull`（`git describe --tags` 显示当前版本）；"
        "用发布包时，解压后的目录可以代替文中的 `~/src/AI_Notion_Obsidian`。",
        f"- **核对已部署的版本**：在 WORK 目录运行 `sha256sum -c --quiet <解压目录>/{TOOLS_MANIFEST}`，没有输出说明清单里的"
        f"模块都与本版相同；再确认 `ls tools/*.py | wc -l` 等于清单行数（`wc -l < <解压目录>/{TOOLS_MANIFEST}`），"
        "即没有多出的旧模块。这些校验和只证明文件完整，Runbook D1 要求的负责人签署另行完成。",
        f"- **新版本通知**：仓库页面 Watch → Custom → Releases，或订阅 https://github.com/{repo}/releases.atom",
        f"- **完整变更**：[CHANGELOG.md]({blob}/CHANGELOG.md) · {compare}",
    ])
    notes = "\n\n".join(part for part in (head, banner, body, footer) if part) + "\n"
    if len(notes) > NOTES_LIMIT:
        raise ReleaseError(f"发布说明有 {len(notes)} 个字符，超过 GitHub 的上限 {NOTES_LIMIT}（release notes too long）："
                           "请精简 CHANGELOG.md 中这一节")
    return notes


# ---------------------------------------------------------------------------------------------------- build

def _git(repo_dir: Path, *args: str) -> bytes:
    try:
        r = subprocess.run(["git", *args], cwd=repo_dir, capture_output=True, check=False)
    except FileNotFoundError:
        raise ReleaseError("找不到 git 命令（git not found）") from None
    if r.returncode != 0:
        command = next(a for k, a in enumerate(args) if a != "-c" and (k == 0 or args[k - 1] != "-c"))
        raise ReleaseError(f"git {command} 失败（failed）：{r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout


def _blob_id(data: bytes, algo: str) -> str:
    return hashlib.new(algo, b"blob %d\0" % len(data) + data).hexdigest()


def tree_files(repo_dir: Path, commit: str) -> dict[str, tuple[int, str]]:
    """path -> (tar mode, blob id) for every file of the commit; symlinks and submodules are refused."""
    files = {}
    for entry in _git(repo_dir, "ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        name = path.decode("utf-8")
        if kind != "blob" or mode not in ("100644", "100755"):
            raise ReleaseError(f"发布包只收普通文件，{name} 是符号链接或子模块（{mode} {kind}; only regular files）")
        files[name] = (0o755 if mode == "100755" else 0o644, oid)
    return files


def tools_manifest(contents: dict[str, bytes]) -> str:
    """`sha256sum` list of the modules a deployment copies into WORK/tools (deployment guide 3 and 12), relative to
    WORK. deploy/ is left out: it is copied once at installation and an upgrade never refreshes it."""
    prefix = f"{WORK_DIR}/tools/"
    return "".join(f"{hashlib.sha256(contents[name]).hexdigest()}  tools/{name[len(prefix):]}\n"
                   for name in sorted(contents)
                   if name.startswith(prefix) and re.fullmatch(r"[^/]+\.py", name[len(prefix):]))


def _read_tar(data: bytes, gz: bool) -> dict[str, tuple[int, bytes]]:
    out = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz" if gz else "r:") as t:
        for m in t.getmembers():
            if m.isdir():
                continue
            if not m.isfile():
                raise ReleaseError(f"发布包里有非普通文件 {m.name}（unexpected archive member）")
            out[m.name] = (m.mode, t.extractfile(m).read())
    return out


def _mismatches(got: dict[str, tuple[int, bytes]], files: dict[str, tuple[int, str]], prefix: str, algo: str,
                generated: dict[str, str]) -> list[str]:
    """Archive members that differ from the commit's files (path, mode, blob id) plus the generated files."""
    want = {prefix + name for name in files} | {prefix + name for name in generated}
    problems = set(got) ^ want
    for name, (mode, oid) in files.items():
        member = got.get(prefix + name)
        if member is not None and (member[0] != mode or _blob_id(member[1], algo) != oid):
            problems.add(prefix + name)
    for name, text in generated.items():
        member = got.get(prefix + name)
        if member is not None and member != (0o644, text.encode()):
            problems.add(prefix + name)
    return sorted(problems)


def build(version: Version, ref: str = "HEAD", out_dir: Path = ROOT / "dist", repo_dir: Path = ROOT) -> list[Path]:
    """Write dist/AI_Notion_Obsidian-vX.Y.Z.tar.gz and dist/SHA256SUMS.txt from the tracked files of ref.

    The archive is made by git archive with every setting that could change its content or bytes pinned
    (end-of-line conversion, tar.umask, the gzip command), then read back and compared with the commit: the same
    paths, modes and blob ids, plus the generated files. Nothing is read from the working tree, so local edits and
    ignored run data never get in. With the same git and zlib, rebuilding a commit gives the same bytes."""
    out_dir = Path(out_dir).resolve()
    commit = _git(repo_dir, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()
    algo = _git(repo_dir, "rev-parse", "--show-object-format").decode().strip()
    files = tree_files(repo_dir, commit)
    clash = sorted(set(files) & set(GENERATED))
    if clash:
        raise ReleaseError(f"仓库里不能有发布包要生成的文件（generated names are tracked）：{', '.join(clash)}")
    pinned = ["-c", "core.autocrlf=false", "-c", "core.eol=lf", "-c", "tar.umask=0022",
              "-c", "tar.tar.gz.command=git archive gzip"]
    plain = _read_tar(_git(repo_dir, *pinned, "archive", "--format=tar", commit), gz=False)
    problems = _mismatches(plain, files, "", algo, {})
    if problems:
        raise ReleaseError("git archive 的结果与提交不一致（archive does not match the commit; check .gitattributes "
                           f"export-ignore / export-subst / filters）：{', '.join(problems[:10])}")
    contents = {name: data for name, (_, data) in plain.items()}
    generated = {"VERSION": f"{version}\n", TOOLS_MANIFEST: tools_manifest(contents)}
    prefix = f"{PROJECT}-{version.tag}/"
    out_dir.mkdir(parents=True, exist_ok=True)
    tarball = out_dir / tarball_name(version)
    extra = [f"--add-virtual-file={prefix}{name}:{text}" for name, text in generated.items()]
    _git(repo_dir, *pinned, "archive", "--format=tar.gz", f"--prefix={prefix}", *extra, "-o", str(tarball), commit)
    problems = _mismatches(_read_tar(tarball.read_bytes(), gz=True), files, prefix, algo, generated)
    if problems:
        tarball.unlink()
        raise ReleaseError("git archive 的结果与提交不一致（archive does not match the commit; check .gitattributes "
                           f"export-ignore / export-subst / filters）：{', '.join(problems[:10])}")
    checksums = out_dir / CHECKSUMS
    checksums.write_text(f"{hashlib.sha256(tarball.read_bytes()).hexdigest()}  {tarball.name}\n", encoding="utf-8")
    return [tarball, checksums]


# ---------------------------------------------------------------------------------------------------- CLI

def _repo_slug(arg: str | None) -> str:
    slug = arg or os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug):
        raise ReleaseError(f"仓库名「{slug}」应为 OWNER/NAME（repository must be OWNER/NAME）")
    return slug


def _annotate(level: str, title: str, message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        esc = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{level} title={title}::{esc}")


def cmd_check(a) -> int:
    changelog = read_changelog(Path(a.changelog))
    releases = changelog.releases
    state = (f"{len(releases)} 个版本小节，最新 {releases[0].version}（{releases[0].date}）" if releases
             else "还没有版本小节（no version sections yet）")
    print(f"✓ CHANGELOG.md 结构正确（valid）：{state}")
    if not a.tag:
        return 0
    version = Version.from_tag(a.tag)
    outputs = {"tag": version.tag, "version": str(version), "prerelease": str(version.prerelease).lower()}
    try:
        section = notes_section(changelog, version)
        print(f"✓ {version.tag}：发布说明取自 CHANGELOG.md 第 {section.line} 行「## {section.heading}」（notes found）")
        outputs["notes_ready"] = "true"
    except ReleaseError as e:
        if not a.rehearsal:
            raise
        outputs["notes_ready"] = "false"
        msg = f"正式发布 {version.tag} 现在会停在这一步（a real release would stop here）：{e}"
        _annotate("warning", "release.py check", msg)
        print(f"! {msg}")
    if a.github_output:
        with open(a.github_output, "a", encoding="utf-8") as fh:
            fh.writelines(f"{k}={v}\n" for k, v in outputs.items())
    return 0


def cmd_notes(a) -> int:
    version = Version.from_tag(a.tag)
    notes = render_notes(read_changelog(Path(a.changelog)), version, _repo_slug(a.repo), a.rehearsal)
    if a.output:
        Path(a.output).write_text(notes, encoding="utf-8")
        print(f"✓ 已写出 {a.output}（{len(notes)} 个字符; release notes written）")
    else:
        sys.stdout.write(notes)
    return 0


def cmd_build(a) -> int:
    for p in build(Version.from_tag(a.tag), a.ref, Path(a.output_dir), Path(a.repo_dir)):
        print(f"✓ {p}  {p.stat().st_size:,} 字节（bytes）  sha256 {hashlib.sha256(p.read_bytes()).hexdigest()}")
    return 0


HELP = f"""发布新版本（release procedure, maintainer）：
  1. 开发时把面向部署者和使用者的变更写进 CHANGELOG.md 的「## [{UNRELEASED}]」，条目写在「### 分类」下面：
     {' / '.join(CATEGORIES)}（分类后可以接说明，如「### 变更（升级须知）」）。
  2. 发版 PR（release PR）：把「## [{UNRELEASED}]」下的内容移到新标题「## [X.Y.Z] - YYYY-MM-DD」下，上面留一个空的
     「## [{UNRELEASED}]」；本地检查 python3 -I -B .github/scripts/release.py check --tag vX.Y.Z；CI 通过后合并到 main。
     从按日期记录的旧条目（如「## 2026-11-29：…」）开始的第一个版本：把它的标题改成「## [X.Y.Z] - YYYY-MM-DD」，
     原标题改为正文第一行，上面加一个空的「## [{UNRELEASED}]」。
  3. 给 main 打标签并推送（tag main; push one tag at a time）：
       git fetch origin && git tag -a vX.Y.Z -m vX.Y.Z origin/main && git push origin vX.Y.Z
  4. GitHub Actions 的 Release 工作流依次：核对标签（语义化版本、提交在 main 上、CHANGELOG 有这一版、还没有 Release）、
     运行 CI（含完整离线测试套件）、构建发布包和说明、发布前再核对标签没有移动并决定是否标为 Latest，然后创建
     GitHub Release 并上传附件。已有的 Release 不会被修改或删除。
  失败时（on failure）：
     - 临时故障（runner、网络、GitHub）：Re-run failed jobs。重跑用的是同一个提交，改不了 CHANGELOG 或代码问题。
     - Release 还没有创建（check、CI、构建失败）：修好并合并后，删除这个还没发布的标签再给 main 重新打
       （git push origin :refs/tags/vX.Y.Z && git tag -d vX.Y.Z），或者直接用下一个修订号。
     - Release 已经发布：不要移动或删除它的标签（never move a released tag），有问题就发布下一个修订号。
  预演（rehearsal）：Actions → Release → Run workflow，选分支、输入版本号：同样的 CHANGELOG 检查、CI、构建和发布前检查，
     不创建 Release；不检查“提交在 main 上”和“标签没有移动”。这一版还没有可用的说明时只警告，并预览「未发布」
     或最上面的日期条目。
  预发布（pre-release）：v1.2.0-rc.1 这样的标签可以不写自己的小节，说明取自「## [{UNRELEASED}]」，标记为 Pre-release，
     不会成为 Latest。
版本号（versioning）：不兼容的改动（配置、状态文件、命令行、部署步骤）升主版本号，新增功能升次版本号，只修问题升修订号。"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="release.py", epilog=HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 description="CHANGELOG 检查、发布说明与发布包 / CHANGELOG checks, release notes, bundle")
    ap.add_argument("--changelog", default=str(CHANGELOG), help="CHANGELOG.md 路径 / path (default: repository's)")
    ap.add_argument("--repo-dir", default=str(ROOT), help="git 仓库目录 / git repository (default: this one)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check", help="检查 CHANGELOG.md，可加 --tag / validate CHANGELOG.md (and a tag)")
    p.add_argument("--tag", help="版本标签，例如 v1.2.0 / version tag")
    p.add_argument("--rehearsal", action="store_true",
                   help="预演：这一版没有可用的说明时只警告 / rehearsal: missing notes only warn")
    p.add_argument("--github-output", metavar="FILE", help="追加 tag/version/prerelease/notes_ready / $GITHUB_OUTPUT")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("notes", help="输出这个标签的发布说明 / print the release notes of a tag")
    p.add_argument("tag", help="版本标签，例如 v1.2.0 / version tag")
    p.add_argument("--repo", help=f"OWNER/NAME（默认 $GITHUB_REPOSITORY 或 {DEFAULT_REPO}）")
    p.add_argument("--rehearsal", action="store_true", help="预演：没有可用的说明时显示预览 / rehearsal preview")
    p.add_argument("--output", metavar="FILE", help="写到文件（默认标准输出）/ write to FILE")
    p.set_defaults(func=cmd_notes)
    p = sub.add_parser("build", help="构建发布包和 SHA256SUMS.txt / build the bundle and SHA256SUMS.txt")
    p.add_argument("tag", help="发布包的版本标签，例如 v1.2.0 / version tag of the bundle")
    p.add_argument("--ref", default="HEAD", help="取文件的提交，只取已提交的文件（默认 HEAD）/ commit to package")
    p.add_argument("--output-dir", default=str(ROOT / "dist"), help="输出目录（默认 dist/）/ output directory")
    p.set_defaults(func=cmd_build)
    a = ap.parse_args(argv)
    try:
        return a.func(a)
    except (ReleaseError, OSError) as e:
        _annotate("error", f"release.py {a.cmd}", str(e))
        print(f"✗ {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
