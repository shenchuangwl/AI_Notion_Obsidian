#!/usr/bin/env python3
"""Tests for tools/site_config.py (config/site.json: the workspace, teamspaces and paths a deployment serves).

a. Defaults (no site file): every wired module constant still equals the literal the tools hard-coded before the
   site file existed (commit BASE_COMMIT). Those literals name the original deployment's workspace, so this file keeps
   only their fingerprints (sha256 of repr(value), OLD_FP); test_fingerprints_match_base_commit recomputes them from
   `git show BASE_COMMIT:...` when the history is available. Notion UI strings are written out. The nmig_path default
   is the notion-migration/ next to WORK: the old literal for the original WORK, this repository's copy here. The
   class is skipped when a site file is in effect (a deployment's own config/site.json or $NOTION_OBSIDIAN_SITE_CONFIG).
b. site_config.load() on temp site files: REQUIRED keys (each one reported when missing), optional keys, overrides,
   comments, id normalisation, every refusal (the verify_vault C09 name rules via name_problems, hidden and reserved
   names, the index file name length, UI-label clashes, nested or equal paths, control characters, lone surrogates),
   which file is read (absolute $NOTION_OBSIDIAN_SITE_CONFIG; anything at DEFAULT_FILE that is not a regular file).
c. Child processes (python3 -I -B -c, cwd = tools/, NOTION_OBSIDIAN_SITE_CONFIG = a temp file): a custom site reaches
   every wired module; an invalid site file stops every tool at import with "site config error: ..."; WORK/config/
   site.json of a temp WORK (site_config.py copied) is found without the variable, a dangling link or a directory
   there stops the tool, and the nmig default is that WORK's sibling.
d. snapshot.py's token-workspace guard, run as a child against tools/tests/fake_notion.py (127.0.0.1): mismatch ->
   exit 5 + the ABORT text and nothing crawled; users/me without bot.workspace_id -> exit 1 + its own ABORT text;
   the site's own (non-default) workspace id -> the crawl runs.
e. refresh: the failure help for a workspace mismatch and for sidebar evidence of other teamspaces,
   check_sidebar_teamspaces, whole rounds (test_refresh_pause's fake tool runner) whose snapshot.py exits 5 / 1, whose
   --use-snapshot snapshot belongs to another workspace, or whose sidebar names other teamspaces; the realpath
   comparisons of Round.publish_args, _dispatch, publish_vault, rollback, writeback._paths and wb_apply.Paths.
f. capture_sidebar in node (mock DOM of test_refresh_pause, child with a custom site file): teamspaces named
   "Open Source" / "More Ideas" are found by their exact name; a bare "Open" / "More" button is never chosen.
g. verify_vault.row_prop_keys accepts prop_<name> for every property name the exporter prefixes (Tag, Alias, ...).

Isolation: no site file is created in the repo; children get a temp HOME, NOTION_MIGRATE_ENV_FILE = a missing file,
HTTPS_PROXY = a closed local port (no https:// request can leave the host) and nmig_path = the repo's own
notion-migration or a temp copy of it. Without a site file nmig_path is the notion-migration/ next to WORK, i.e. this
repository's copy, so no import in this process reads the package installed for the original deployment.

Run (from the repo root):
  python3 -I -B -m unittest discover -s notion-obsidian/tools/tests -p 'test_site_config.py' -v
"""
import argparse
import ast
import contextlib
import hashlib
import importlib
import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
WORK = os.path.dirname(TOOLS)
REPO = os.path.dirname(WORK)
REPO_NMIG = os.path.join(REPO, "notion-migration")
EXAMPLE = os.path.join(REPO, "examples", "site.example.json")
BASE_COMMIT = "3da57e5"   # the last commit with the hard-coded site values
for _p in (TOOLS, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import site_config  # noqa: E402  (standard library only)
import refresh  # noqa: E402
import test_refresh_pause as trp  # noqa: E402  (fake tool runner for whole refresh rounds, node mock DOM)

ENV_VAR = site_config.ENV_VAR
SiteConfigError = site_config.SiteConfigError
PLACEHOLDER = re.compile(r"%[A-Z][A-Z_]*%")
NODE = shutil.which("node")


def fp(value):
    return hashlib.sha256(repr(value).encode("utf-8")).hexdigest()


# sha256(repr(v)) of the values hard-coded at BASE_COMMIT (they name the original workspace, see the docstring)
OLD_FP = {
    "teamspaces": "6b0d660500bbc0bb3080ba791685a8d8812566afd432b3d671b91c8336eb0c0f",           # list
    "teamspaces tuple": "c6652eea6bc5f533903a8a8d2b0a6307696f9664e7b6dc3ec96795dfe178f9ec",     # wb_scan
    "first teamspace": "cfe8c1694523de017d0282d3f6f641e6398dca00990381b282a283229df4d811",      # md2blocks, wb_plan
    "workspace id": "7dd884a3336666440fe217f1d80f3597c054f6763bdffa69e8912527257d0018",         # snapshot guard
    "start page": "9608c6d6316dc70dc18ab762b7eec4a8a6d66b7f4c04147b9b1a61a5d6aee027",
    "index title": "eab5d512bc107fb1198de47abf3f408f42974b577b23e435afbbb741f2a8f493",
    "index rel": "3f9c140be289e7ef4900af49f6ceaab0a2b4a61e15c7f8a34091dffbe4df4eda",
    "README_LINES": "3648b61c736bcccf750b3696a6e75e06e0e02ca107c293e38ca152d77d181eab",
    "README_LINES_NEXT": "228eaaa2f8469fa2dd490488d0c7d0087c67304d97236366d5f32b96ea2be20e",
    "vault": "d15932eddcf4b6721f11e59fb32548dccc9b0a940c02cb24797ff2bec47a3790",
    "prod_work": "035d3afbb2d8caaf5a461c23a0c683ddeeacec81e04a267be97b8d752a9b764d",
    "nmig": "47864199b527b03fa6503df178bd8c8e583f58937ff41c4c171cf5a0aae7655e",
    "TASK_SECTIONS": "4a240397c63fa1715b78282ccf5b8604ae3c60bea4a194057b1ba8ae3a466ae4",
    "FIX_STEPS_NEW_ROOT": "6573aee54530cc4074766700bb01dc379edf826c060886389ccb4d5ddde58a5d",
}
# Notion UI strings, the opencli session name and the C01 title of BASE_COMMIT (generic, so written out)
OLD_SESSION = "nmig_ro_sidebar"
OLD_ADD_PREFIXES = ["添加到 ", "Add a page to ", "Add page to ", "Add to "]
OLD_OUT_OF_SCOPE_SKIP = ("最近", "Recents", "收藏", "Favorites", "即将开始的活动", "Upcoming")
OLD_SKIP = ["团队协作区设置", "Teamspace settings", "打开", "Open", "更多", "More"]
OLD_SKIP_LINE = 'const SKIP = ["团队协作区设置", "Teamspace settings", "打开", "Open", "更多", "More"];'
OLD_SECTION = ["即将开始的活动", "最近", "团队协作区", "私人", "收藏", "共享",
               "Upcoming", "Recents", "Teamspaces", "Private", "Favorites", "Shared"]
OLD_C01 = "库顶层：5 个团队协作区文件夹 + Notion_Obsidian，无其他非隐藏项"
DEFAULT_TOOL_MODULES = ("capture_sidebar", "export_obsidian", "verify_vault", "wb_scan", "md2blocks", "wb_plan",
                        "wb_common", "publish_vault", "rollback", "writeback", "wb_apply", "writeback_client",
                        "snapshot", "readonly_client", "assets_fetch", "sortspec", "plugin_bundle", "rehearse")
# every module that reads the site file (directly or through an import) -- an invalid file must stop each of them
SITE_MODULES = ("site_config",) + DEFAULT_TOOL_MODULES + ("refresh", "wb_refetch")
REQUIRED_KEYS = ("workspace_id", "workspace_label", "teamspaces", "sidebar_start_url", "vault", "prod_work",
                 "read_connection_name")
OPTIONAL_KEYS = ("opencli_session", "ui_add_prefixes", "ui_skip_labels", "ui_section_labels", "ui_out_of_scope_skip",
                 "nmig_path")


def custom_site(tmp):
    """A complete site file that differs from the defaults in every key (placeholders only).

    nmig_path is a temp copy of the repo's notion-migration (copy_nmig), because the default is the repo copy."""
    return {
        "_comment": "test site (placeholders)",
        "workspace_id": "0123456789ABCDEF0123456789ABCDEF",
        "workspace_label": "My Workspace",
        "teamspaces": ["Team A", "团队 乙", "Team_C"],
        "sidebar_start_url": "https://app.notion.com/p/" + "0" * 31 + "1",
        "opencli_session": "site_test.sidebar-1",
        "ui_add_prefixes": ["Ajouter à ", "Add to "],
        "ui_skip_labels": ["Paramètres", "Settings"],
        "ui_section_labels": ["Espaces", "Teamspaces"],
        "ui_out_of_scope_skip": ["Récents", "Recents"],
        "vault": os.path.join(tmp, "vaults", "My Vault"),
        "prod_work": os.path.join(tmp, "work"),
        "nmig_path": os.path.join(tmp, "nmig", "notion-migration"),
        "read_connection_name": "My Reader 只读",
    }


def required_site(tmp, **over):
    """A site file with exactly the REQUIRED keys (placeholders, paths under tmp), updated with `over`."""
    site = {"workspace_id": "0" * 31 + "1", "workspace_label": "MyWorkspace", "teamspaces": ["Team A", "Team B"],
            "sidebar_start_url": "https://app.notion.com/p/" + "0" * 31 + "2", "vault": os.path.join(tmp, "vault"),
            "prod_work": os.path.join(tmp, "work"), "read_connection_name": "My Reader"}
    site.update(over)
    return site


def copy_nmig(dest):
    if not os.path.isdir(dest):
        shutil.copytree(REPO_NMIG, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return dest


CUSTOM_WS = "01234567-89ab-cdef-0123-456789abcdef"


def child_env(home, site=None, **extra):
    """A minimal child environment: temp HOME, no dotenv, https:// unreachable, optional site file."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "LANG": "C.UTF-8",
           "TMPDIR": os.environ.get("TMPDIR") or tempfile.gettempdir(),
           "NOTION_MIGRATE_ENV_FILE": os.path.join(home, "absent.env"),
           "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    if site is not None:
        env[ENV_VAR] = site
    env.update(extra)
    return env


def run_child(code, env, *args, cwd=TOOLS, timeout=120):
    return subprocess.run([sys.executable, "-I", "-B", "-c", code, *args], cwd=cwd, env=env, capture_output=True,
                          text=True, timeout=timeout)


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    return path


def default_value_expr(key):
    """The source expression of DEFAULTS[key] in site_config.py, compiled (evaluated with another WORK below)."""
    with open(site_config.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "DEFAULTS" for t in node.targets):
            for k, v in zip(node.value.keys, node.value.values):
                if isinstance(k, ast.Constant) and k.value == key:
                    return compile(ast.Expression(v), "site_config.DEFAULTS", "eval")
    raise AssertionError(f"DEFAULTS[{key!r}] not found in {site_config.__file__}")


# ====================================================================================== a. defaults
def _base_literals():
    """The literals of BASE_COMMIT, read with `git show` (skip when the history is not available)."""
    git = shutil.which("git")
    if git is None:
        raise unittest.SkipTest("git not available")

    def source(name):
        r = subprocess.run([git, "-C", REPO, "show", f"{BASE_COMMIT}:notion-obsidian/tools/{name}.py"],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise unittest.SkipTest(f"commit {BASE_COMMIT} not available: {r.stderr.strip()[:200]}")
        return r.stdout

    def assigned(name, *names):
        ns = {}
        for node in ast.parse(source(name)).body:   # module-level assignments of `names`, in file order
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in node.targets):
                exec(compile(ast.Module([node], []), name, "exec"), ns)  # noqa: S102 - this repo's own history
        return ns

    def one(pattern, name):
        hits = set(re.findall(pattern, source(name)))
        assert len(hits) == 1, (name, pattern, hits)
        return hits.pop()

    cs = assigned("capture_sidebar", "ORDER", "SESSION", "START_PAGE", "ADD_PREFIXES", "OUT_OF_SCOPE_SKIP", "PICK_JS")
    eo = assigned("export_obsidian", "TEAMSPACES", "README_LINES", "OPS_DOC", "README_LINES_NEXT")
    vv = assigned("verify_vault", "SPEC_TEAMSPACES", "TASK_DIR", "INDEX_REL")
    return {
        "teamspaces": [cs["ORDER"], eo["TEAMSPACES"], vv["SPEC_TEAMSPACES"]],
        "teamspaces tuple": [assigned("wb_scan", "TEAMSPACES")["TEAMSPACES"]],
        "first teamspace": [assigned("md2blocks", "RENDER_TS")["RENDER_TS"],
                            one(r'ex\.render_blocks\("wbplan-[a-z-]+", "([^"]+)"', "wb_plan")],
        "workspace id": [one(r'if ws != "([0-9a-f-]{36})"', "snapshot")],
        "start page": [cs["START_PAGE"]],
        "index title": [one(r'"# (\S+ 目录索引)"', "export_obsidian"),
                        one(r'f"\{TASK_DIR\}/(\S+ 目录索引)\.md"', "export_obsidian")],
        "index rel": [vv["INDEX_REL"]],
        "README_LINES": [eo["README_LINES"]],
        "README_LINES_NEXT": [eo["README_LINES_NEXT"]],
        "vault": [assigned(m, k)[k] for m, k in (("wb_common", "PROD_VAULT"), ("publish_vault", "EXPECTED_VAULT"),
                                                  ("rollback", "EXPECTED_VAULT"), ("plugin_bundle", "VAULT"),
                                                  ("rehearse", "FORMAL"))],
        "prod_work": [one(r'production_defaults = root == "([^"]+)"', "wb_common"),
                      assigned("writeback", "PROD_WORK")["PROD_WORK"], assigned("wb_apply", "PROD_WORK")["PROD_WORK"]],
        "nmig": [assigned(m, "NMIG")["NMIG"] for m in ("snapshot", "readonly_client", "assets_fetch")],
        "TASK_SECTIONS": [assigned("sortspec", "TASK_DIR", "TASK_SECTIONS")["TASK_SECTIONS"]],
        "FIX_STEPS_NEW_ROOT": [assigned("refresh", "FIX_STEPS_NEW_ROOT")["FIX_STEPS_NEW_ROOT"]],
        "_ui": {"SESSION": cs["SESSION"], "ADD_PREFIXES": cs["ADD_PREFIXES"],
                "OUT_OF_SCOPE_SKIP": cs["OUT_OF_SCOPE_SKIP"],
                "SKIP": json.loads(re.search(r"^const SKIP = (\[.*\]);$", cs["PICK_JS"], re.M).group(1)),
                "SECTION": json.loads(re.search(r"^const SECTION = (\[.*\]);$", cs["PICK_JS"], re.M).group(1)),
                "SKIP_LINE": re.search(r"^const SKIP = .*$", cs["PICK_JS"], re.M).group(0),
                "C01": one(r'\("C01", "([^"]+)"\)', "verify_vault")},
    }


@unittest.skipIf(site_config.SOURCE is not None, "a site file is in effect: the built-in defaults are not used")
class TestDefaultsKeepOriginalValues(unittest.TestCase):
    """Without a site file every wired constant equals the value hard-coded at BASE_COMMIT (nmig: see below)."""

    @classmethod
    def setUpClass(cls):
        cls.m = {n: importlib.import_module(n) for n in DEFAULT_TOOL_MODULES}
        cls.m["refresh"] = refresh

    def same(self, key, *values):
        for v in values:
            self.assertEqual(fp(v), OLD_FP[key], f"{key}: {v!r} differs from the value hard-coded at {BASE_COMMIT}")

    def test_fingerprints_match_base_commit(self):
        old = _base_literals()
        ui = old.pop("_ui")
        self.assertEqual(set(old), set(OLD_FP))
        for key, values in old.items():
            for v in values:
                self.assertEqual(fp(v), OLD_FP[key], key)
        self.assertEqual(ui, {"SESSION": OLD_SESSION, "ADD_PREFIXES": OLD_ADD_PREFIXES,
                              "OUT_OF_SCOPE_SKIP": OLD_OUT_OF_SCOPE_SKIP, "SKIP": OLD_SKIP, "SECTION": OLD_SECTION,
                              "SKIP_LINE": OLD_SKIP_LINE, "C01": OLD_C01})

    def test_site_config_defaults(self):
        s = site_config
        self.assertIsNone(s.SOURCE)
        self.assertTrue(s.is_default())
        self.assertEqual(s.describe(), f"site config: built-in defaults (sha256 {s.SHA256[:12]})")
        self.same("teamspaces", list(s.DEFAULTS["teamspaces"]), list(s.TEAMSPACES))
        self.same("workspace id", s.DEFAULTS["workspace_id"], s.WORKSPACE_ID)
        self.assertEqual(s.normalize_workspace_id(s.DEFAULTS["workspace_id"]), s.DEFAULTS["workspace_id"])
        self.same("start page", s.SIDEBAR_START_URL)
        self.same("index title", f"{s.WORKSPACE_LABEL} 目录索引")
        self.same("vault", s.VAULT)
        self.same("prod_work", s.PROD_WORK)
        self.assertEqual(s.OPENCLI_SESSION, OLD_SESSION)
        self.assertEqual(list(s.UI_ADD_PREFIXES), OLD_ADD_PREFIXES)
        self.assertEqual(list(s.UI_SKIP_LABELS), OLD_SKIP)
        self.assertEqual(list(s.UI_SECTION_LABELS), OLD_SECTION)
        self.assertEqual(tuple(s.UI_OUT_OF_SCOPE_SKIP), OLD_OUT_OF_SCOPE_SKIP)
        settings, source = s.load(environ={})
        self.assertEqual((settings, source), (s.DEFAULTS, None))
        settings["teamspaces"].append("Team Z")                     # load() hands out copies of the defaults
        self.assertNotIn("Team Z", s.DEFAULTS["teamspaces"])

    def test_nmig_default_is_the_sibling_of_work(self):
        """nmig_path default = <dirname(WORK)>/notion-migration: this repository's copy here, and for the original
        WORK (= the prod_work default, checked above) exactly the path hard-coded at BASE_COMMIT."""
        s = site_config
        self.assertEqual(s.WORK, WORK)
        self.assertEqual(s.DEFAULTS["nmig_path"], os.path.join(os.path.dirname(s.WORK), "notion-migration"))
        self.assertEqual((s.NMIG_PATH, s.DEFAULTS["nmig_path"]), (REPO_NMIG, REPO_NMIG))
        expr = default_value_expr("nmig_path")
        self.assertEqual(eval(expr, {"os": os, "WORK": WORK}), REPO_NMIG)               # noqa: S307 - own source
        original_work = s.DEFAULTS["prod_work"]
        self.same("prod_work", original_work)
        self.same("nmig", eval(expr, {"os": os, "WORK": original_work}))                # noqa: S307
        self.same("nmig", os.path.join(os.path.dirname(original_work), "notion-migration"))

    def test_in_process_nmig_is_the_repo_copy(self):
        importlib.import_module("readonly_client")
        nmig = sys.modules["nmig"]
        self.assertTrue(os.path.abspath(nmig.__file__).startswith(REPO_NMIG + os.sep), nmig.__file__)

    def test_capture_sidebar(self):
        cs = self.m["capture_sidebar"]
        self.assertIsInstance(cs.ORDER, list)
        self.same("teamspaces", cs.ORDER)
        self.assertEqual(cs.SESSION, OLD_SESSION)
        self.same("start page", cs.START_PAGE)
        self.assertEqual(cs.ADD_PREFIXES, OLD_ADD_PREFIXES)
        self.assertEqual(cs.OUT_OF_SCOPE_SKIP, OLD_OUT_OF_SCOPE_SKIP)
        self.assertEqual((cs.SKIP_LABELS, cs.SECTION_LABELS), (OLD_SKIP, OLD_SECTION))

    def test_capture_sidebar_js_keeps_the_old_strings(self):
        cs = self.m["capture_sidebar"]
        for name, js in (("SCAN_JS", cs._js(cs.SCAN_JS)),
                         ("TOGGLE_JS", cs._js(cs.TOGGLE_JS, NAME="Team A", WANT=True))):
            self.assertIsNone(PLACEHOLDER.search(js), f"{name}: {PLACEHOLDER.search(js)}")
            self.assertIn(OLD_SKIP_LINE, js, name)                       # byte-identical line
            sec = re.search(r"^const SECTION = (\[.*\]);$", js, re.M)     # old line had no spaces: compare values
            self.assertIsNotNone(sec, name)
            self.assertEqual(json.loads(sec.group(1)), OLD_SECTION, name)
            add = re.search(r"^const ADD = (\[.*\]);$", js, re.M)
            self.assertEqual(json.loads(add.group(1)), OLD_ADD_PREFIXES, name)
        self.assertIn('const NAME = "Team A", WANT = true;', cs._js(cs.TOGGLE_JS, NAME="Team A", WANT=True))

    def test_exporter(self):
        eo = self.m["export_obsidian"]
        self.assertIsInstance(eo.TEAMSPACES, list)
        self.same("teamspaces", eo.TEAMSPACES)
        self.same("index title", eo.INDEX_TITLE)
        self.same("README_LINES", eo.README_LINES)
        self.same("README_LINES_NEXT", eo.README_LINES_NEXT)
        self.same("README_LINES" if eo.renderer_bytes_frozen() else "README_LINES_NEXT", eo.readme_lines())
        self.assertIs(eo.readme_lines(), eo.README_LINES if eo.renderer_bytes_frozen() else eo.README_LINES_NEXT)

    def test_verifier(self):
        vv = self.m["verify_vault"]
        self.assertIsInstance(vv.SPEC_TEAMSPACES, list)
        self.same("teamspaces", vv.SPEC_TEAMSPACES)
        self.same("index rel", vv.INDEX_REL)
        self.assertEqual(vv.CHECK_TITLES["C01"], OLD_C01)               # same title text under the defaults

    def test_writeback_side_teamspaces(self):
        self.assertIsInstance(self.m["wb_scan"].TEAMSPACES, tuple)
        self.same("teamspaces tuple", self.m["wb_scan"].TEAMSPACES)
        self.same("first teamspace", self.m["md2blocks"].RENDER_TS, self.m["wb_plan"].wb_scan.TEAMSPACES[0])

    def test_paths(self):
        m = self.m
        self.same("vault", m["wb_common"].PROD_VAULT, m["publish_vault"].EXPECTED_VAULT, m["rollback"].EXPECTED_VAULT,
                  m["plugin_bundle"].VAULT, m["rehearse"].FORMAL, refresh.VAULT)
        self.same("prod_work", m["wb_common"].PROD_WORK, m["writeback"].PROD_WORK, m["wb_apply"].PROD_WORK)
        self.assertEqual([m["snapshot"].NMIG, m["readonly_client"].NMIG, m["assets_fetch"].NMIG,
                          m["writeback_client"].NMIG], [REPO_NMIG] * 4)       # the sibling of this WORK
        wc = m["wb_common"]
        cd = f"cd {shlex.quote(wc.WORK)} && "
        self.assertEqual(wc.cli_command("refresh", vault=wc.PROD_VAULT), cd + "python3 -I tools/refresh.py")
        other = os.path.join(tempfile.gettempdir(), "other vault")
        self.assertEqual(wc.cli_command("refresh", vault=other),
                         cd + f"python3 -I tools/refresh.py --vault {shlex.quote(other)} --allow-other-vault")

    def test_snapshot_guard_and_sortspec_and_refresh_texts(self):
        self.same("workspace id", site_config.WORKSPACE_ID)
        self.assertEqual(self.m["snapshot"].EXIT_WORKSPACE_MISMATCH, 5)
        ss = self.m["sortspec"]
        self.same("TASK_SECTIONS", ss.TASK_SECTIONS)
        self.assertEqual(ss.INDEX_NOTE, self.m["export_obsidian"].INDEX_TITLE + ".md")
        self.same("FIX_STEPS_NEW_ROOT", refresh.FIX_STEPS_NEW_ROOT)
        self.assertIn(f"浏览器会话 {OLD_SESSION} 仍登录 Notion", refresh.FIX_STEPS_SIDEBAR)


# ====================================================================================== b. load()
class TestLoad(unittest.TestCase):
    """site_config.load(path) on temp files (the module-level settings of this process are not touched)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="site-load-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.n = 0

    def site(self, **over):
        return required_site(self.tmp, **over)

    def without(self, *keys):
        return {k: v for k, v in self.site().items() if k not in keys}

    def write(self, obj=None, raw=None):
        self.n += 1
        path = os.path.join(self.tmp, f"site{self.n}.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(raw if raw is not None else json.dumps(obj, ensure_ascii=False))
        return path

    def load(self, obj=None, raw=None):
        return site_config.load(self.write(obj, raw), environ={})[0]

    def refused(self, pattern, obj=None, raw=None):
        path = self.write(obj, raw)
        with self.assertRaisesRegex(SiteConfigError, pattern) as cm:
            site_config.load(path, environ={})
        self.assertTrue(str(cm.exception).startswith(path + ": "), str(cm.exception))   # names the file
        return str(cm.exception)

    def refused_name(self, problem, key="teamspaces item", **over):
        """A name refused with exactly `problem` (the message after 'cannot be used as a vault name: ')."""
        msg = self.refused(rf"{re.escape(key)} .* cannot be used as a vault name: ", self.site(**over))
        self.assertEqual(msg.split("cannot be used as a vault name: ", 1)[1], problem, msg)
        return msg

    # ---------------------------------------------------------------- required / optional keys
    def test_required_and_optional_keys(self):
        self.assertEqual(site_config.REQUIRED, REQUIRED_KEYS)
        self.assertEqual(set(site_config.DEFAULTS) - set(site_config.REQUIRED), set(OPTIONAL_KEYS))
        self.assertEqual(set(self.site()), set(REQUIRED_KEYS))           # the fixture sets exactly these

    def test_each_missing_required_key_is_listed(self):
        for key in REQUIRED_KEYS:
            with self.subTest(key=key):
                msg = self.refused(rf"missing required keys: {key} \(a site file must set all of ", self.without(key))
                self.assertIn(f"must set all of {', '.join(REQUIRED_KEYS)}; see examples/site.example.json)", msg)
        msg = self.refused(r"missing required keys: ", self.without("vault", "workspace_id", "prod_work"))
        self.assertIn("missing required keys: workspace_id, vault, prod_work (", msg)      # REQUIRED order
        for obj in ({}, {"_comment": "only a comment"}):
            with self.subTest(obj=obj):
                self.refused(rf"missing required keys: {re.escape(', '.join(REQUIRED_KEYS))} \(", obj)
        # a comment key does not count, and a partial file never inherits the original deployment's values
        self.refused(r"missing required keys: vault \(", dict(self.without("vault"), _vault="/srv/vault"))
        self.refused(r"missing required keys: workspace_id, workspace_label, sidebar_start_url, vault, prod_work, "
                     r"read_connection_name \(", {"teamspaces": ["Team A"]})
        self.refused(r"vault must be a non-empty string", self.site(vault=None))     # present but null: invalid

    def test_optional_keys_may_be_left_out(self):
        site = self.site()
        settings = self.load(site)
        for key in OPTIONAL_KEYS:
            self.assertEqual(settings[key], site_config.DEFAULTS[key], key)
        expected = dict(site, workspace_id="00000000-0000-0000-0000-000000000001")
        self.assertEqual({k: settings[k] for k in REQUIRED_KEYS}, expected)
        given = {"opencli_session": "other_session", "ui_add_prefixes": ["Ajouter à "],
                 "ui_skip_labels": ["Réglages"], "ui_section_labels": ["Espaces"],
                 "ui_out_of_scope_skip": ["Récents"], "nmig_path": os.path.join(self.tmp, "nmig")}
        self.assertEqual(set(given), set(OPTIONAL_KEYS))
        for key, value in given.items():
            with self.subTest(key=key):
                s = self.load(self.site(**{key: value}))
                self.assertEqual(s[key], value)
                for other in OPTIONAL_KEYS:
                    if other != key:
                        self.assertEqual(s[other], site_config.DEFAULTS[other], other)

    # ---------------------------------------------------------------- accepted
    def test_full_override(self):
        site = custom_site(self.tmp)
        path = self.write(site)
        settings, source = site_config.load(path, environ={})
        self.assertEqual(source, path)
        expected = {k: v for k, v in site.items() if not k.startswith("_")}
        expected["workspace_id"] = CUSTOM_WS
        self.assertEqual(settings, expected)
        self.assertEqual(set(settings), set(site_config.DEFAULTS))
        for k in site_config.DEFAULTS:
            self.assertNotEqual(settings[k], site_config.DEFAULTS[k], k)     # the fixture really changes every key

    def test_underscore_keys_are_comments(self):
        settings = self.load(self.site(_comment="说明", _note=[1, {"x": None}], _=3, workspace_label="Commented"))
        self.assertNotIn("_comment", settings)
        self.assertEqual(settings["workspace_label"], "Commented")
        self.assertEqual(set(settings), set(site_config.DEFAULTS))

    def test_workspace_id_forms_normalise_to_dashed_lower_case(self):
        for v in ("0123456789abcdef0123456789abcdef", "0123456789ABCDEF0123456789ABCDEF", CUSTOM_WS,
                  CUSTOM_WS.upper(), " 01234567-89ab-cdef-0123-456789abcdef "):
            with self.subTest(v=v):
                self.assertEqual(self.load(self.site(workspace_id=v))["workspace_id"], CUSTOM_WS)
                self.assertEqual(site_config.normalize_workspace_id(v), CUSTOM_WS)

    def test_ui_strings_keep_their_edge_spaces(self):
        s = self.load(self.site(ui_add_prefixes=["Ajouter à ", "Add to "], ui_skip_labels=[" Open", "More "]))
        self.assertEqual(s["ui_add_prefixes"], ["Ajouter à ", "Add to "])
        self.assertEqual(s["ui_skip_labels"], [" Open", "More "])

    def test_names_and_paths(self):
        s = self.load(self.site(teamspaces=["Team A", "研发 文档", "ops-notes_1", "Straße", "v1.2 notes", "Café"],
                                vault="/srv/obsidian/../vaults/My Vault/", nmig_path="/opt//nmig"))
        self.assertEqual(s["teamspaces"], ["Team A", "研发 文档", "ops-notes_1", "Straße", "v1.2 notes", "Café"])
        self.assertEqual((s["vault"], s["nmig_path"]), ("/srv/vaults/My Vault", "/opt/nmig"))

    def test_example_file_is_refused_only_for_its_workspace_id_placeholder(self):
        with open(EXAMPLE, encoding="utf-8") as fh:
            example = json.load(fh)
        self.assertTrue(set(REQUIRED_KEYS) <= set(example), "the example must name every required key")
        with self.assertRaisesRegex(SiteConfigError, r"workspace_id must be 32 hex digits"):
            site_config.load(EXAMPLE, environ={})
        example["workspace_id"] = "0" * 32
        settings = self.load(example)                                   # everything else in it is valid
        self.assertEqual(settings["workspace_id"], "00000000-0000-0000-0000-000000000000")

    # ---------------------------------------------------------------- refused
    def test_unknown_and_duplicate_keys(self):
        msg = self.refused(r"unknown key 'colour'", self.site(colour="blue"))
        self.assertIn("keys starting with '_' are comments", msg)
        self.refused(r"unknown key 'Teamspaces'", self.site(Teamspaces=["Team A"]))     # keys are case-sensitive
        self.refused(r"duplicate key 'workspace_label'", raw='{"workspace_label": "A", "workspace_label": "B"}')
        self.refused(r"duplicate key 'x'", raw='{"_c": {"x": 1, "x": 2}}')            # also inside comments

    def test_not_one_object_or_not_json(self):
        for raw in ("[]", '"Team A"', "null", "3"):
            with self.subTest(raw=raw):
                self.refused(r"must hold one JSON object", raw=raw)
        for raw in ('{"teamspaces": ["Team A",]}', "", "{'a': 1}", '{"a": NaN'):
            with self.subTest(raw=raw):
                self.refused(r"cannot read JSON \((JSONDecodeError|ValueError)", raw=raw)
        with open(os.path.join(self.tmp, "bad.json"), "wb") as fh:
            fh.write(b'{"workspace_label": "\xff"}')
        with self.assertRaisesRegex(SiteConfigError, r"cannot read JSON \(UnicodeDecodeError"):
            site_config.load(os.path.join(self.tmp, "bad.json"), environ={})

    def test_teamspaces_list(self):
        self.refused(r"teamspaces must be a non-empty list", self.site(teamspaces=[]))
        self.refused(r"teamspaces must be a non-empty list", self.site(teamspaces="Team A"))
        self.refused(r"teamspaces item must be a non-empty string", self.site(teamspaces=["Team A", 1]))
        self.refused(r"teamspaces item must be a non-empty string", self.site(teamspaces=[""]))
        self.refused(r"teamspaces item must be a non-empty string", self.site(teamspaces=["   "]))

    def test_forbidden_characters(self):
        for c in '\\/:*?"<>|#^[]':
            with self.subTest(c=c):
                self.refused_name(f"contains {c}", teamspaces=["Team A", f"Team{c}B"])
        self.refused_name("contains # |", teamspaces=["a#b|c"])                    # all of them, sorted
        self.refused_name("contains /", key="workspace_label", workspace_label="My/Workspace")

    def test_vault_name_rules_of_c09(self):
        for name, problem in (("Café", "is not in Unicode NFC form"),        # decomposed é
                              ("50% done", "contains %"),
                              ("Wait...more", "contains ..."),
                              ("Notes.", "ends with a dot"),
                              ("Team  A", "has two spaces in a row"),
                              ("a" * 256, "is longer than 255 bytes"),
                              ("字" * 86, "is longer than 255 bytes"),
                              ("50%...", "contains %; contains ...; ends with a dot")):
            with self.subTest(name=name[:20]):
                self.refused_name(problem, teamspaces=["Team A", name])
        for name, problem in (("My%Site", "contains %"), ("My...Site", "contains ..."),
                              ("My  Site", "has two spaces in a row"), ("Sité", "is not in Unicode NFC form")):
            with self.subTest(label=name):
                self.refused_name(problem, key="workspace_label", workspace_label=name)
        ok = self.load(self.site(teamspaces=["a" * 255, "字" * 85, "x.y", "x..y", "Team_A-1 (2)"]))["teamspaces"]
        self.assertEqual(ok, ["a" * 255, "字" * 85, "x.y", "x..y", "Team_A-1 (2)"])

    def test_hidden_and_reserved_names(self):
        for name in (".hidden", ".obsidian", "..x."):
            with self.subTest(name=name):
                msg = self.refused(r"cannot be used as a vault name: .*starts with a dot \(hidden\)",
                                   self.site(teamspaces=["Team A", name]))
                self.assertIn(f"teamspaces item {name!r} ", msg)
        for name in ("Notion_Obsidian", "notion_obsidian", "NOTION_OBSIDIAN", "_attachments", "_Attachments",
                     "_templates", "_TEMPLATES"):
            with self.subTest(name=name):
                self.refused_name("is reserved for the tool", teamspaces=["Team A", name])
        self.refused_name("is reserved for the tool", key="workspace_label", workspace_label="notion_obsidian")
        self.refused_name("starts with a dot (hidden)", key="workspace_label", workspace_label=".Site")
        ok = ["Notion_Obsidian 2", "attachments", "templates", "_attachments_old"]
        self.assertEqual(self.load(self.site(teamspaces=ok))["teamspaces"], ok)

    def test_label_length_counts_the_index_file_suffix(self):
        suffix = len(site_config.INDEX_SUFFIX.encode("utf-8"))
        self.assertEqual((site_config.INDEX_SUFFIX, suffix), (" 目录索引.md", 16))
        room = 255 - suffix
        for label in ("a" * room, "字" * (room // 3)):
            with self.subTest(n=len(label)):
                self.assertEqual(self.load(self.site(workspace_label=label))["workspace_label"], label)
        for label in ("a" * (room + 1), "字" * (room // 3 + 1)):
            with self.subTest(n=len(label)):
                self.refused_name("is longer than 255 bytes", key="workspace_label", workspace_label=label)
        # the same length is fine for a teamspace (a folder name has no suffix)
        self.assertEqual(self.load(self.site(teamspaces=["a" * (room + 1)]))["teamspaces"], ["a" * (room + 1)])

    def test_teamspace_equal_to_a_ui_label(self):
        for name in ("Open", "open", "MORE", "Teamspaces", "recents", "打开", "团队协作区", "Teamspace settings"):
            with self.subTest(name=name):
                msg = self.refused(rf"teamspaces {re.escape(name)}: equal to a Notion UI label \(ui_skip_labels / "
                                   r"ui_section_labels\), the sidebar capture could not tell them apart",
                                   self.site(teamspaces=["Team A", name]))
                self.assertNotIn("Team A", msg.split(": equal to", 1)[0])
        msg = self.refused(r"equal to a Notion UI label", self.site(teamspaces=["Open", "Team A", "More"]))
        self.assertIn("teamspaces Open, More: ", msg)                              # every clash listed
        ok = ["Open Source", "More Ideas", "Opener", "Shared Notes"]
        self.assertEqual(self.load(self.site(teamspaces=ok))["teamspaces"], ok)    # a prefix is not a clash
        # the site's own UI labels (edge spaces stripped, casefold); "Open" is free once it is no UI label
        self.refused(r"teamspaces réglages: equal to a Notion UI label",
                     self.site(teamspaces=["réglages"], ui_skip_labels=[" Réglages "]))
        self.refused(r"teamspaces ESPACES: equal to a Notion UI label",
                     self.site(teamspaces=["ESPACES"], ui_section_labels=["Espaces"]))
        s = self.load(self.site(teamspaces=["Open", "More"], ui_skip_labels=["Réglages"], ui_section_labels=["Espaces"]))
        self.assertEqual(s["teamspaces"], ["Open", "More"])

    def test_paths_must_be_separate_directories(self):
        t = self.tmp
        work, vault = os.path.join(t, "work"), os.path.join(t, "vault")
        os.makedirs(work)
        link = os.path.join(t, "link-to-work")
        os.symlink(work, link)
        default_nmig = site_config.DEFAULTS["nmig_path"]
        for over, pair in (
                ({"vault": work}, ("vault", "prod_work")),                                     # equal
                ({"vault": work + "/"}, ("vault", "prod_work")),                               # equal after normpath
                ({"vault": os.path.join(work, "vault")}, ("vault", "prod_work")),              # vault inside WORK
                ({"prod_work": os.path.join(vault, "work")}, ("vault", "prod_work")),          # WORK inside vault
                ({"vault": link}, ("vault", "prod_work")),                                     # equal via a link
                ({"vault": os.path.join(link, "vault")}, ("vault", "prod_work")),              # inside via a link
                ({"nmig_path": vault}, ("vault", "nmig_path")),
                ({"nmig_path": os.path.join(vault, "nmig")}, ("vault", "nmig_path")),
                ({"nmig_path": os.path.join(work, "notion-migration")}, ("prod_work", "nmig_path")),
                ({"nmig_path": t}, ("vault", "nmig_path")),                                    # holds both
                ({"vault": os.path.join(default_nmig, "vault")}, ("vault", "nmig_path"))):     # default nmig_path
            with self.subTest(over=over):
                s = dict(self.site(), **over)
                a, b = pair
                msg = self.refused(rf"{a} and {b} must be separate directories, neither inside the other", s)
                self.assertTrue(msg.endswith(f"({os.path.normpath(s[a])} / "
                                             f"{os.path.normpath(s.get(b) or default_nmig)})"), msg)
        for over in ({"vault": os.path.join(t, "work2")}, {"vault": os.path.join(t, "wor")},   # siblings, prefixes
                     {"nmig_path": os.path.join(t, "work-nmig")},
                     {"vault": os.path.join(t, "a", "vault"), "prod_work": os.path.join(t, "b", "work"),
                      "nmig_path": os.path.join(t, "c", "notion-migration")}):
            with self.subTest(ok=over):
                self.load(dict(self.site(), **over))

    def test_control_characters_and_lone_surrogates(self):
        for ch in ("\x00", "\x08", "\x1b", "\x1f", "\x7f", "\x85", "\x9f"):
            with self.subTest(ch=hex(ord(ch))):
                self.refused(r"read_connection_name must not contain control characters",
                             self.site(read_connection_name=f"Reader{ch}1"))
        for key, over in (("teamspaces item", {"teamspaces": ["Team\x1bA"]}),
                          ("teamspaces item", {"teamspaces": ["Team\tA"]}),
                          ("workspace_label", {"workspace_label": "My\nWorkspace"}),
                          ("sidebar_start_url", {"sidebar_start_url": "https://app.notion.com/p/x\r"}),
                          ("vault", {"vault": os.path.join(self.tmp, "vault\x00")}),
                          ("ui_add_prefixes item", {"ui_add_prefixes": ["Add to\x7f"]}),
                          ("ui_skip_labels item", {"ui_skip_labels": ["Open\x85"]})):
            with self.subTest(key=key, over=over):
                self.refused(rf"{re.escape(key)} must not contain control characters", self.site(**over))
        for key, over in (("read_connection_name", {"read_connection_name": "Reader \ud800"}),
                          ("read_connection_name", {"read_connection_name": "Reader \udfff"}),
                          ("teamspaces item", {"teamspaces": ["Team \udc00A"]}),
                          ("workspace_label", {"workspace_label": "Site\ud83d"}),
                          ("ui_add_prefixes item", {"ui_add_prefixes": ["Add \ud800 to "]}),
                          ("vault", {"vault": os.path.join(self.tmp, "v\udfff")})):
            with self.subTest(key=key, over=repr(over)):
                raw = json.dumps(self.site(**over))                 # ensure_ascii: the surrogate is written as \\uXXXX
                self.assertRegex(raw, r"\\ud[89a-f][0-9a-f]{2}")
                self.refused(rf"{re.escape(key)} is not valid UTF-8 text", raw=raw)
        raw = json.dumps(self.site(read_connection_name="Reader \U0001F600"))   # a valid pair: one character
        self.assertIn("\\ud83d\\ude00", raw)
        self.assertEqual(self.load(raw=raw)["read_connection_name"], "Reader \U0001F600")

    def test_edge_spaces(self):
        for name in (" Team A", "Team A ", "Team A　", " Team A"):
            with self.subTest(name=name):
                self.refused(r"must not start or end with spaces", self.site(teamspaces=[name]))
        self.refused(r"read_connection_name must not start or end with spaces", self.site(read_connection_name=" Reader"))

    def test_relative_paths(self):
        for key in ("vault", "prod_work", "nmig_path"):
            for v in ("vaults/My Vault", "./work", "~/Obsidian/notion-migration"):
                with self.subTest(key=key, v=v):
                    self.refused(rf"{key} must be an absolute path", self.site(**{key: v}))
            self.refused(rf"{key} must be a non-empty string", self.site(**{key: ""}))

    def test_session_url_id_and_ui_lists(self):
        for v in ("bad session", "", "x" * 65, "会话", "a/b", 7):
            with self.subTest(session=v):
                self.refused(r"opencli_session must be 1-64 letters", self.site(opencli_session=v))
        self.assertEqual(self.load(self.site(opencli_session="x" * 64))["opencli_session"], "x" * 64)
        for v in ("http://app.notion.com/p/" + "0" * 32, "app.notion.com/p/x", "ftp://x", "HTTPS://x"):
            with self.subTest(url=v):
                self.refused(r"sidebar_start_url must be an https:// link", self.site(sidebar_start_url=v))
        for v in ("not-an-id", "0" * 31, "0" * 33, "g" * 32, 123, None):
            with self.subTest(ws=v):
                self.refused(r"workspace_id must be", self.site(workspace_id=v))
        for key in ("ui_add_prefixes", "ui_skip_labels", "ui_section_labels", "ui_out_of_scope_skip"):
            with self.subTest(key=key):
                self.refused(rf"{key} must be a non-empty list", self.site(**{key: []}))
                self.refused(rf"{key} must be a non-empty list", self.site(**{key: "Add to "}))
                self.refused(rf"{key} item must be a non-empty string", self.site(**{key: [" "]}))
        self.refused(r"read_connection_name must be a non-empty string", self.site(read_connection_name=""))

    # ---------------------------------------------------------------- which file
    def test_file_precedence(self):
        a = self.write(self.site(workspace_label="SiteA"))
        b = self.write(self.site(workspace_label="SiteB"))
        with mock.patch.object(site_config, "DEFAULT_FILE", b):
            settings, source = site_config.load(environ={})
            self.assertEqual((settings["workspace_label"], source), ("SiteB", b))
            self.assertEqual(settings, site_config.load(b, environ={})[0])
            self.assertEqual(site_config.load(environ={ENV_VAR: a})[1], a)          # the variable wins
            self.assertEqual(site_config.load(environ={ENV_VAR: ""})[1], b)         # empty = not set
            self.assertEqual(site_config.load(a, environ={ENV_VAR: b})[1], a)       # an explicit path wins
        with mock.patch.object(site_config, "DEFAULT_FILE", os.path.join(self.tmp, "absent", "site.json")):
            self.assertEqual(site_config.load(environ={}), (site_config.DEFAULTS, None))

    def test_missing_files(self):
        missing = os.path.join(self.tmp, "nope.json")
        with self.assertRaisesRegex(SiteConfigError,
                                    rf"{ENV_VAR} names a file that does not exist: {re.escape(missing)}"):
            site_config.load(environ={ENV_VAR: missing})
        with self.assertRaisesRegex(SiteConfigError, r"cannot read JSON \(FileNotFoundError"):
            site_config.load(missing, environ={})
        with self.assertRaisesRegex(SiteConfigError, r"does not exist"):
            site_config.load(environ={ENV_VAR: self.tmp})                         # a directory is not a file

    def test_env_variable_must_be_an_absolute_path(self):
        good = self.write(self.site())
        rel = os.path.relpath(good)                                  # names an existing file, relative to the cwd
        for v in ("site.json", "config/site.json", "./site.json", "../config/site.json", "~/site.json", rel):
            with self.subTest(v=v):
                with self.assertRaises(SiteConfigError) as cm:
                    site_config.load(environ={ENV_VAR: v})
                self.assertEqual(str(cm.exception), f"{ENV_VAR} must be an absolute path, got {v!r}")
        self.assertEqual(site_config.load(environ={ENV_VAR: good})[1], good)

    def test_default_file_that_is_not_a_regular_file(self):
        def at_default(make):
            d = tempfile.mkdtemp(dir=self.tmp)
            path = os.path.join(d, "config", "site.json")
            os.makedirs(os.path.dirname(path))
            make(path)
            return path

        good = self.write(self.site(workspace_label="Linked"))
        cases = (("dangling link", lambda p: os.symlink(os.path.join(self.tmp, "absent.json"), p)),
                 ("directory", os.mkdir),
                 ("link to a directory", lambda p: os.symlink(self.tmp, p)),
                 ("link loop", lambda p: os.symlink(p, p)))
        for what, make in cases:
            with self.subTest(what=what):
                path = at_default(make)
                with mock.patch.object(site_config, "DEFAULT_FILE", path):
                    with self.assertRaises(SiteConfigError) as cm:
                        site_config.load(environ={})
                    self.assertEqual(str(cm.exception), f"{path} exists but is not a readable regular file")
                    self.assertEqual(site_config.load(environ={ENV_VAR: good})[1], good)   # the variable wins
        path = at_default(lambda p: os.symlink(good, p))                 # a link to a regular file is a site file
        with mock.patch.object(site_config, "DEFAULT_FILE", path):
            settings, source = site_config.load(environ={})
        self.assertEqual((settings["workspace_label"], source), ("Linked", path))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any file")
    def test_unreadable_default_file(self):
        path = self.write(self.site())
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o600)
        with mock.patch.object(site_config, "DEFAULT_FILE", path):
            with self.assertRaisesRegex(SiteConfigError, rf"^{re.escape(path)}: cannot read JSON \(PermissionError"):
                site_config.load(environ={})


class TestNameProblems(unittest.TestCase):
    """site_config.name_problems = the verify_vault C09 component rules (_component_issues)."""

    CASES = (("Team A", []), ("研发 文档", []), ("x.y", []), ("Straße", []), ("a" * 255, []), ("字" * 85, []),
             ("Team#A", ["contains #"]), ("a#b|c", ["contains # |"]), ("[x]", ["contains [ ]"]),
             ("Café", ["is not in Unicode NFC form"]),
             ("50% done", ["contains %"]),
             ("Wait...more", ["contains ..."]),
             (" Team", ["starts or ends with a space"]), ("Team ", ["starts or ends with a space"]),
             ("\tTeam", ["starts or ends with a space"]),
             ("Notes.", ["ends with a dot"]),
             ("Team  A", ["has two spaces in a row"]), ("Team \tA", ["has two spaces in a row"]),
             ("a" * 256, ["is longer than 255 bytes"]), ("字" * 86, ["is longer than 255 bytes"]),
             ("50%...", ["contains %", "contains ...", "ends with a dot"]),
             ("x  ", ["starts or ends with a space", "has two spaces in a row"]))

    def test_each_rule(self):
        for name, want in self.CASES:
            with self.subTest(name=name[:20]):
                self.assertEqual(site_config.name_problems(name), want)

    def test_same_verdict_as_verify_vault_c09(self):
        import verify_vault as vv
        self.assertEqual(site_config.FORBIDDEN_NAME_CHARS, vv.FORBIDDEN_NAME_CHARS)
        for name, want in self.CASES:
            with self.subTest(folder=name[:20]):
                self.assertEqual(bool(vv._component_issues(name, True)), bool(want), vv._component_issues(name, True))
        for label in ("MySite", "My Site", "My%Site", "My...Site", "My  Site", "Sité", "a" * 239, "a" * 240,
                      "x#y"):
            with self.subTest(index_file=label[:20]):
                name = label + site_config.INDEX_SUFFIX
                self.assertEqual(bool(vv._component_issues(name, False)), bool(site_config.name_problems(name)))


# ====================================================================================== c. children
PROBE = r"""
import argparse, json, os, sys
sys.path.insert(0, os.getcwd())
import site_config as S
import capture_sidebar as cs, export_obsidian as eo, verify_vault as vv, wb_scan, md2blocks, wb_plan, wb_common
import publish_vault, rollback, writeback, wb_apply, writeback_client, snapshot, readonly_client, assets_fetch
import sortspec, refresh, plugin_bundle, rehearse, wb_refetch
import nmig
other = os.path.join(os.path.dirname(S.PROD_WORK), "elsewhere")
v = {
    "source": S.SOURCE, "describe": S.describe(), "sha": S.SHA256, "all_default": S.is_default(),
    "readme_default": S.is_default("workspace_label", "teamspaces", "prod_work"),
    "workspace_id": S.WORKSPACE_ID, "label": S.WORKSPACE_LABEL, "read_connection_name": S.READ_CONNECTION_NAME,
    "cs": {k: getattr(cs, k) for k in ("ORDER", "SESSION", "START_PAGE", "ADD_PREFIXES", "SKIP_LABELS",
                                        "SECTION_LABELS", "OUT_OF_SCOPE_SKIP")},
    "js_scan": cs._js(cs.SCAN_JS), "js_toggle": cs._js(cs.TOGGLE_JS, NAME="Team A", WANT=False),
    "eo": {"TEAMSPACES": eo.TEAMSPACES, "INDEX_TITLE": eo.INDEX_TITLE, "readme": eo.readme_lines(),
           "site_readme": eo.site_readme_lines(), "OPS_DOC": eo.OPS_DOC},
    "vv": {"SPEC_TEAMSPACES": vv.SPEC_TEAMSPACES, "INDEX_REL": vv.INDEX_REL},
    "c01": vv.CHECK_TITLES["C01"],
    "wb_scan": wb_scan.TEAMSPACES, "wb_plan_scan": wb_plan.wb_scan.TEAMSPACES, "RENDER_TS": md2blocks.RENDER_TS,
    "vault": [wb_common.PROD_VAULT, publish_vault.EXPECTED_VAULT, rollback.EXPECTED_VAULT, refresh.VAULT,
              plugin_bundle.VAULT, rehearse.FORMAL, refresh.Paths().vault],
    "prod_work": [wb_common.PROD_WORK, writeback.PROD_WORK, wb_apply.PROD_WORK],
    "nmig": [snapshot.NMIG, readonly_client.NMIG, assets_fetch.NMIG, writeback_client.NMIG],
    "nmig_file": nmig.__file__,
    "sortspec": {"INDEX_NOTE": sortspec.INDEX_NOTE, "first": list(sortspec.TASK_SECTIONS[0])},
    "fix_new_root": refresh.FIX_STEPS_NEW_ROOT, "fix_sidebar": refresh.FIX_STEPS_SIDEBAR,
    "cli_prod": wb_common.cli_command("refresh", vault=wb_common.PROD_VAULT),
    "cli_other": wb_common.cli_command("refresh", vault=other),
    "apply_vault_prod": wb_apply.Paths(work=S.PROD_WORK).vault, "apply_vault_other": wb_apply.Paths(work=other).vault,
    "wb_paths_prod": writeback._paths(argparse.Namespace(work=S.PROD_WORK, vault=None)).vault,
    "wb_paths_other": writeback._paths(argparse.Namespace(work=other, vault=None)).vault,
    "types": {"cs.ORDER": type(cs.ORDER).__name__, "cs.OUT_OF_SCOPE_SKIP": type(cs.OUT_OF_SCOPE_SKIP).__name__,
              "wb_scan": type(wb_scan.TEAMSPACES).__name__, "eo": type(eo.TEAMSPACES).__name__,
              "vv": type(vv.SPEC_TEAMSPACES).__name__},
}
print(json.dumps(v, ensure_ascii=False))
"""


class TestCustomSiteInChildren(unittest.TestCase):
    """The site file reaches every wired module; an invalid one stops every tool before it does anything."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="site-child-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.home = os.path.join(cls.tmp, "home")
        os.makedirs(cls.home)
        cls.site = custom_site(cls.tmp)
        copy_nmig(cls.site["nmig_path"])
        cls.site_path = write_json(os.path.join(cls.tmp, "cfg", "site.json"), cls.site)
        r = run_child(PROBE, child_env(cls.home, cls.site_path))
        cls.probe_error = None if r.returncode == 0 else f"exit {r.returncode}\n{r.stderr[-3000:]}"
        cls.v = json.loads(r.stdout) if r.returncode == 0 else None

    def setUp(self):
        if self.v is None:
            self.fail(f"probe failed: {self.probe_error}")

    def test_site_config_in_the_child(self):
        v, s = self.v, self.site
        self.assertEqual(v["source"], self.site_path)
        self.assertEqual(v["describe"], f"site config: {self.site_path} (sha256 {v['sha'][:12]})")
        self.assertFalse(v["all_default"])
        self.assertFalse(v["readme_default"])
        self.assertEqual(v["workspace_id"], CUSTOM_WS)
        self.assertEqual((v["label"], v["read_connection_name"]), (s["workspace_label"], s["read_connection_name"]))

    def test_capture_sidebar(self):
        v, s = self.v, self.site
        self.assertEqual(v["cs"], {"ORDER": s["teamspaces"], "SESSION": s["opencli_session"],
                                   "START_PAGE": s["sidebar_start_url"], "ADD_PREFIXES": s["ui_add_prefixes"],
                                   "SKIP_LABELS": s["ui_skip_labels"], "SECTION_LABELS": s["ui_section_labels"],
                                   "OUT_OF_SCOPE_SKIP": s["ui_out_of_scope_skip"]})
        self.assertEqual((v["types"]["cs.ORDER"], v["types"]["cs.OUT_OF_SCOPE_SKIP"]), ("list", "tuple"))
        for name in ("js_scan", "js_toggle"):
            js = v[name]
            self.assertIsNone(PLACEHOLDER.search(js), name)
            for key, var in (("ui_add_prefixes", "ADD"), ("ui_skip_labels", "SKIP"), ("ui_section_labels", "SECTION")):
                self.assertIn(f"const {var} = {json.dumps(s[key], ensure_ascii=False)};", js, (name, var))
            for old in OLD_SKIP[:2] + OLD_SECTION[:3] + OLD_ADD_PREFIXES[:1]:
                self.assertNotIn(json.dumps(old, ensure_ascii=False), js, (name, old))
        self.assertIn('const NAME = "Team A", WANT = false;', v["js_toggle"])

    def test_exporter_and_verifier(self):
        v, s = self.v, self.site
        label, names = s["workspace_label"], s["teamspaces"]
        self.assertEqual(v["eo"]["TEAMSPACES"], names)
        self.assertEqual(v["eo"]["INDEX_TITLE"], f"{label} 目录索引")
        self.assertEqual(v["eo"]["readme"], v["eo"]["site_readme"])
        readme = "\n".join(v["eo"]["readme"])
        self.assertIn(f"本库由 Notion 工作区 {label} 的 3 个团队协作区导出生成（Team A、团队 乙、Team_C）。", readme)
        self.assertIn(f"`{label} 目录索引`", readme)
        self.assertIn(f"`{s['prod_work']}/`", readme)
        for old in [site_config.DEFAULTS["workspace_label"], site_config.DEFAULTS["prod_work"],
                    site_config.DEFAULTS["vault"], v["eo"]["OPS_DOC"]] + list(site_config.DEFAULTS["teamspaces"]):
            self.assertNotIn(old, readme)
        self.assertEqual(v["vv"], {"SPEC_TEAMSPACES": names, "INDEX_REL": f"Notion_Obsidian/{label} 目录索引.md"})
        self.assertEqual(v["c01"], "库顶层：3 个团队协作区文件夹 + Notion_Obsidian，无其他非隐藏项")
        self.assertEqual((v["types"]["eo"], v["types"]["vv"]), ("list", "list"))
        self.assertEqual(v["sortspec"]["INDEX_NOTE"], f"{label} 目录索引.md")
        self.assertEqual(v["sortspec"]["first"][2], f"/:files. {label} 目录索引.md")

    def test_writeback_side(self):
        v, names = self.v, self.site["teamspaces"]
        self.assertEqual((v["wb_scan"], v["wb_plan_scan"], v["types"]["wb_scan"]), (names, names, "tuple"))
        self.assertEqual(v["RENDER_TS"], names[0])

    def test_paths_and_nmig(self):
        v, s = self.v, self.site
        self.assertEqual(v["vault"], [s["vault"]] * 7)
        self.assertEqual(v["prod_work"], [s["prod_work"]] * 3)
        self.assertEqual(v["nmig"], [s["nmig_path"]] * 4)
        self.assertTrue(os.path.abspath(v["nmig_file"]).startswith(s["nmig_path"] + os.sep), v["nmig_file"])
        self.assertEqual(v["cli_prod"], f"cd {shlex.quote(WORK)} && python3 -I tools/refresh.py")   # the site's vault
        self.assertTrue(v["cli_other"].endswith("--allow-other-vault"), v["cli_other"])
        self.assertEqual((v["apply_vault_prod"], v["apply_vault_other"]), (s["vault"], None))
        self.assertEqual((v["wb_paths_prod"], v["wb_paths_other"]), (s["vault"], None))

    def test_refresh_hints(self):
        v, s = self.v, self.site
        self.assertIn(f"添加读连接“{s['read_connection_name']}”", v["fix_new_root"])
        self.assertIn(f"浏览器会话 {s['opencli_session']} 仍登录 Notion", v["fix_sidebar"])
        self.assertNotIn(OLD_SESSION, v["fix_sidebar"])

    # ---------------------------------------------------------------- invalid site files
    def bad_site(self, name, obj=None, raw=None):
        path = os.path.join(self.tmp, "bad", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(raw if raw is not None else json.dumps(obj, ensure_ascii=False))
        return path

    def assert_stopped(self, r, *needles, what=""):
        self.assertNotEqual(r.returncode, 0, what)
        self.assertEqual(r.returncode, 1, (what, r.stderr[-500:]))
        self.assertIn("site config error: ", r.stderr, what)
        for n in needles:
            self.assertIn(n, r.stderr, what)
        self.assertNotIn("Traceback", r.stderr, what)                      # one clean message
        self.assertEqual(r.stdout, "", what)

    def test_invalid_site_stops_every_tool_at_import(self):
        bad = self.bad_site("unknown.json", dict(custom_site(self.tmp), colour="blue"))
        env = child_env(self.home, bad)
        for mod in SITE_MODULES:
            with self.subTest(module=mod):
                r = run_child(f"import os, sys\nsys.path.insert(0, os.getcwd())\nimport {mod}\nprint('imported')", env)
                self.assert_stopped(r, f"site config error: {bad}: unknown key 'colour'", what=mod)

    def test_invalid_site_stops_the_scripts(self):
        bad = self.bad_site("hidden.json", dict(custom_site(self.tmp), teamspaces=["Team A", ".hidden"]))
        env = child_env(self.home, bad)
        for argv in (["snapshot.py", "--roots", "roots.json", "--db", "snap.db"], ["assets_fetch.py", "--db", "x.db"],
                     ["capture_sidebar.py"], ["refresh.py", "--help"], ["writeback.py", "status"],
                     ["export_obsidian.py", "--help"], ["verify_vault.py", "--help"], ["publish_vault.py", "--help"]):
            with self.subTest(argv=argv[0]):
                r = subprocess.run([sys.executable, "-I", "-B", os.path.join(TOOLS, argv[0])] + argv[1:], cwd=self.tmp,
                                   env=env, capture_output=True, text=True, timeout=120)
                self.assert_stopped(r, "teamspaces item '.hidden' cannot be used as a vault name: starts with a dot "
                                       "(hidden)", what=argv[0])

    def test_unreadable_missing_partial_or_relative_site_file(self):
        code = "import os, sys\nsys.path.insert(0, os.getcwd())\nimport refresh"
        r = run_child(code, child_env(self.home, self.bad_site("broken.json", raw='{"teamspaces": [')))
        self.assert_stopped(r, "cannot read JSON (JSONDecodeError", what="bad JSON")
        missing = os.path.join(self.tmp, "bad", "absent.json")
        r = run_child(code, child_env(self.home, missing))
        self.assert_stopped(r, f"{ENV_VAR} names a file that does not exist: {missing}", what="missing")
        r = run_child(code, child_env(self.home, self.bad_site("dup.json", raw='{"vault": "/a", "vault": "/b"}')))
        self.assert_stopped(r, "duplicate key 'vault'", what="duplicate")
        partial = self.bad_site("partial.json", {"teamspaces": ["Team A"], "workspace_label": "Partial"})
        r = run_child(code, child_env(self.home, partial))
        self.assert_stopped(r, f"site config error: {partial}: missing required keys: workspace_id, sidebar_start_url, "
                               "vault, prod_work, read_connection_name (", what="partial")
        rel = os.path.relpath(self.site_path, TOOLS)                   # an existing file, relative to the child's cwd
        r = run_child(code, child_env(self.home, rel))
        self.assert_stopped(r, f"site config error: {ENV_VAR} must be an absolute path, got {rel!r}", what="relative")


SITE_PROBE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import site_config as S
print(json.dumps({"file": S.__file__, "work": S.WORK, "default_file": S.DEFAULT_FILE, "source": S.SOURCE,
                  "nmig": S.NMIG_PATH, "label": S.WORKSPACE_LABEL, "teamspaces": list(S.TEAMSPACES)},
                 ensure_ascii=False))
"""


class TestDefaultFileOfATempWork(unittest.TestCase):
    """site_config.py copied to <tmp>/work/tools: WORK/config/site.json is found without the variable; anything
    there that is not a regular file stops the tool; the nmig default is the notion-migration/ next to that WORK."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="site-work-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.work = os.path.join(self.tmp, "work")
        self.tools = os.path.join(self.work, "tools")
        for d in (self.home, self.tools, os.path.join(self.work, "config")):
            os.makedirs(d)
        shutil.copy2(site_config.__file__, os.path.join(self.tools, "site_config.py"))
        self.default_file = os.path.join(self.work, "config", "site.json")

    def probe(self, site=None, cwd=None):
        return run_child(SITE_PROBE, child_env(self.home, site), self.tools, cwd=cwd or self.tmp)

    def ok(self, r):
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        v = json.loads(r.stdout)
        self.assertEqual(v["file"], os.path.join(self.tools, "site_config.py"))
        self.assertEqual((v["work"], v["default_file"]), (self.work, self.default_file))
        return v

    def stopped(self, r, message):
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr[-2000:])
        self.assertEqual(r.stderr, f"site config error: {message}\n")

    def test_no_site_file_gives_the_defaults_and_the_sibling_nmig(self):
        v = self.ok(self.probe())
        self.assertIsNone(v["source"])
        self.assertEqual(v["nmig"], os.path.join(self.tmp, "notion-migration"))      # not this repo's copy
        self.assertEqual(v["teamspaces"], list(site_config.DEFAULTS["teamspaces"]))

    def test_work_config_site_json_is_read_without_the_variable(self):
        write_json(self.default_file, required_site(self.tmp, workspace_label="Temp Work", teamspaces=["Team W"]))
        v = self.ok(self.probe())
        self.assertEqual((v["source"], v["label"], v["teamspaces"]), (self.default_file, "Temp Work", ["Team W"]))
        self.assertEqual(v["nmig"], os.path.join(self.tmp, "notion-migration"))      # optional key left out

    def test_dangling_link_or_directory_at_the_default_file_stops_the_tool(self):
        for what, make in (("dangling link", lambda p: os.symlink(os.path.join(self.tmp, "absent.json"), p)),
                           ("directory", os.mkdir)):
            with self.subTest(what=what):
                make(self.default_file)
                try:
                    self.stopped(self.probe(), f"{self.default_file} exists but is not a readable regular file")
                    good = write_json(os.path.join(self.tmp, "elsewhere", "site.json"),
                                      required_site(self.tmp, workspace_label="Named"))
                    v = self.ok(self.probe(site=good))                            # the variable wins
                    self.assertEqual((v["source"], v["label"]), (good, "Named"))
                finally:
                    if os.path.islink(self.default_file):
                        os.unlink(self.default_file)
                    else:
                        os.rmdir(self.default_file)

    def test_relative_variable_is_refused_even_when_it_names_the_file(self):
        write_json(self.default_file, required_site(self.tmp))
        self.stopped(self.probe(site="config/site.json", cwd=self.work),
                     f"{ENV_VAR} must be an absolute path, got 'config/site.json'")


# ====================================================================================== d. snapshot guard
SNAPSHOT_RUNNER = r"""
import os, sys
tools, base = sys.argv[1], sys.argv[2]
sys.path.insert(0, tools)
sys.argv = [os.path.join(tools, "snapshot.py")] + sys.argv[3:]
import readonly_client
readonly_client.API = base                       # the fake is the only API this child can reach
import snapshot
assert os.path.dirname(os.path.abspath(snapshot.__file__)) == tools, snapshot.__file__
_make = snapshot.make_read_client
snapshot.make_read_client = lambda *a, **kw: _make(*a, **dict(kw, base_url=base))
snapshot.main()
"""


class TestSnapshotWorkspaceGuard(unittest.TestCase):
    """snapshot.py main() in a child (tools copied to a temp WORK) against FakeNotion with a non-default workspace."""

    FAKE_WS = "9f8e7d6c-5b4a-4321-8fed-cba987654321"
    OTHER_WS = "11111111-2222-4333-8444-555555555555"

    @classmethod
    def setUpClass(cls):
        from fake_notion import FakeNotion
        cls.tmp = tempfile.mkdtemp(prefix="site-guard-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.home = os.path.join(cls.tmp, "home")
        cls.work = os.path.join(cls.tmp, "work")
        cls.tools = os.path.join(cls.work, "tools")
        for d in (cls.home, cls.tools, os.path.join(cls.work, "state")):
            os.makedirs(d)
        for f in os.listdir(TOOLS):                    # snapshot.py writes WORK/state, WORK/blobs: a temp WORK
            if f.endswith(".py"):
                shutil.copy2(os.path.join(TOOLS, f), os.path.join(cls.tools, f))
        cls.fake = FakeNotion(workspace_id=cls.FAKE_WS, tokens={
            "ro": {"caps": {"read", "user_info"}, "roots": {"*"}, "secret": "tok-ro-site-guard"}})
        cls.base = cls.fake.start()
        cls.addClassCleanup(cls.fake.stop)
        cls.page = cls.fake.add_page("Guard Home", children=[
            {"type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": "guard body"}}]}}])
        cls.roots = write_json(os.path.join(cls.tmp, "roots.json"), [
            {"id": cls.page, "title": "Guard Home", "teamspace": "Team A", "teamspace_order": 1, "root_order": 1}])

    def run_snapshot(self, site_ws, name):
        site = write_json(os.path.join(self.tmp, f"site-{name}.json"), required_site(
            self.tmp, workspace_id=site_ws, workspace_label="My Workspace", teamspaces=["Team A"],
            prod_work=self.work, nmig_path=REPO_NMIG))
        db = os.path.join(self.tmp, f"snap-{name}.db")
        self.fake.clear_requests()
        env = child_env(self.home, site, NOTION_TARGET_TOKEN=self.fake.secret("ro"))
        r = run_child(SNAPSHOT_RUNNER, env, self.tools, self.base, "--roots", self.roots, "--db", db,
                      "--workers", "1", "--rate", "100", "--no-comments", cwd=self.tools, timeout=300)
        return r, site, db

    def test_mismatch_aborts_with_exit_5_before_reading_content(self):
        r, site, db = self.run_snapshot(self.OTHER_WS, "mismatch")
        self.assertEqual(r.returncode, 5, r.stderr[-2000:])
        self.assertIn(f"ABORT: token workspace mismatch ({self.FAKE_WS}): this deployment serves workspace "
                      f"{self.OTHER_WS} (site config: {site} (sha256 ", r.stderr)
        self.assertIn(f'set "workspace_id": "{self.FAKE_WS}" in config/site.json', r.stderr)
        self.assertFalse(os.path.exists(db), "nothing is stored after the guard fails")
        self.assertEqual([(q["method"], q["path"], q["token"]) for q in self.fake.requests],
                         [("GET", "users/me", "ro")])

    def test_users_me_without_workspace_id_aborts_with_exit_1(self):
        """A token whose users/me carries no bot.workspace_id (not an internal integration): generic exit 1."""
        bot = self.fake.bot_id("ro")
        for what, body in (("bot without workspace_id", {"object": "user", "id": bot, "type": "bot", "bot": {}}),
                           ("no bot object", {"object": "user", "id": bot, "type": "person", "person": {}})):
            with self.subTest(what=what):
                self.fake.clear_faults()
                self.addCleanup(self.fake.clear_faults)
                self.fake.inject("GET", r"^users/me$", status=200, body=body, times=None)
                r, _site, db = self.run_snapshot(self.FAKE_WS, "no-ws")
                self.assertEqual(r.returncode, 1, r.stderr[-2000:])
                self.assertIn("ABORT: users/me returned no bot.workspace_id (use the token of the read-only internal "
                              "integration)", r.stderr)
                self.assertNotIn("token workspace mismatch", r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertFalse(os.path.exists(db), "nothing is stored after the guard fails")
                self.assertEqual([(q["method"], q["path"], q["token"], q["fault"]) for q in self.fake.requests],
                                 [("GET", "users/me", "ro", True)])

    def test_the_sites_own_workspace_passes_the_guard(self):
        r, _site, db = self.run_snapshot(self.FAKE_WS.replace("-", "").upper(), "match")   # normalised by site_config
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertNotIn("ABORT", r.stderr)
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
            pages = [x[0] for x in con.execute("SELECT id FROM objects WHERE kind='page'")]
        finally:
            con.close()
        self.assertEqual(meta.get("workspace_id"), self.FAKE_WS)
        self.assertIn(self.page, pages)
        self.assertEqual(self.fake.writes(), [])
        self.assertEqual({q["token"] for q in self.fake.requests}, {"ro"})


# ====================================================================================== e. refresh
def _help(needle):
    return next(h for h in refresh.FAILURE_HELP if h[0] == needle)


MISMATCH_ERROR = "snapshot failed: token workspace mismatch (see config/site.json workspace_id)"
OTHER_WS = "11111111-2222-4333-8444-555555555555"


class TestRefreshMismatchHelp(unittest.TestCase):
    def test_explain_failure_gives_the_mismatch_help(self):
        snapshot_error = (f"snapshot failed: token workspace mismatch ({OTHER_WS}): the snapshot is of another "
                          f"workspace than config/site.json workspace_id {site_config.WORKSPACE_ID}")
        for err in (MISMATCH_ERROR, snapshot_error):
            with self.subTest(err=err[:60]):
                why, step = refresh.explain_failure({"error": err, "run_id": "R9"})
                self.assertEqual(why, _help("token workspace mismatch")[1])
                self.assertNotEqual(why, _help("snapshot failed")[1])
                self.assertNotIn("网络", why)
                for s in ("logs/refresh_R9.log", "ABORT", "config/site.json", "workspace_id"):
                    self.assertIn(s, step)
        needles = [h[0] for h in refresh.FAILURE_HELP]
        self.assertLess(needles.index("token workspace mismatch"), needles.index("snapshot failed"))

    def test_other_snapshot_failures_keep_the_network_help(self):
        self.assertEqual(refresh.explain_failure({"error": "snapshot failed", "run_id": "R9"})[0],
                         _help("snapshot failed")[1])


class TestCheckSidebarTeamspaces(unittest.TestCase):
    """refresh.check_sidebar_teamspaces: the evidence must be made for exactly the site's teamspaces."""

    SITE_TS = ("Team A", "Team B")

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="site-sidebar-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch.object(site_config, "TEAMSPACES", self.SITE_TS)
        p.start()
        self.addCleanup(p.stop)

    def evidence(self, required="unset", roots=()):
        d = {"order_match": True, "roots": [{"id": trp.uid(i + 1), "title": f"R{i}", "teamspace": ts,
                                             "teamspace_order": 1, "root_order": i + 1} for i, ts in enumerate(roots)]}
        if required != "unset":
            d["teamspace_order_required"] = required
        path = os.path.join(self.tmp, "sidebar_20991231T2359.json")
        trp.jdump(d, path)
        return path

    def refused(self, path):
        with self.assertRaises(RuntimeError) as cm:
            refresh.check_sidebar_teamspaces(path)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("sidebar teamspaces differ from config/site.json: sidebar_20991231T2359.json "
                                       "was made for "), msg)
        self.assertTrue(msg.endswith("; site.json teamspaces = ['Team A', 'Team B']"), msg)
        return msg

    def test_passes(self):
        for required, roots in ((["Team A", "Team B"], ["Team A", "Team B", "Team A"]), (["Team A", "Team B"], []),
                                (("Team A", "Team B"), ["Team B"]), ("unset", ["Team A"]), ("unset", []),
                                (None, ["Team B"])):
            with self.subTest(required=required, roots=roots):
                self.assertIsNone(refresh.check_sidebar_teamspaces(self.evidence(required, roots)))

    def test_refused(self):
        msg = self.refused(self.evidence(["Team A"], ["Team A"]))                  # one teamspace missing
        self.assertIn("was made for ['Team A'], roots outside site.json: none;", msg)
        msg = self.refused(self.evidence(["Team B", "Team A"], []))                # other order
        self.assertIn("was made for ['Team B', 'Team A'], roots outside site.json: none;", msg)
        msg = self.refused(self.evidence(["Team A", "Team B", "Team C"], []))      # one more
        self.assertIn("was made for ['Team A', 'Team B', 'Team C']", msg)
        msg = self.refused(self.evidence(["Team A", "Team B"], ["Team A", "General", "Elsewhere", "General"]))
        self.assertIn("roots outside site.json: ['Elsewhere', 'General'];", msg)
        msg = self.refused(self.evidence("unset", ["Team B", "Other"]))            # no required list: the roots
        self.assertIn("was made for ['Other'], roots outside site.json: ['Other'];", msg)
        msg = self.refused(self.evidence(["team a", "team b"], []))                # names are compared exactly
        self.assertIn("was made for ['team a', 'team b']", msg)

    def test_explain_failure(self):
        with self.assertRaises(RuntimeError) as cm:
            refresh.check_sidebar_teamspaces(self.evidence(["Team Z"], ["Team Z"]))
        err = str(cm.exception)
        why, step = refresh.explain_failure({"error": err, "run_id": "R9"})
        detail = err.split(":", 1)[1].strip()
        self.assertEqual(why, _help("sidebar teamspaces differ")[1].format(detail=detail[:200], run="R9"))
        self.assertTrue(why.startswith("侧栏证据里的团队协作区与 config/site.json 的 teamspaces 不一致（"), why)
        self.assertIn("['Team Z']", why)
        self.assertIn("没有向库内写入任何笔记", why)
        self.assertNotIn("网络", why)
        self.assertIn("config/site.json", step)
        self.assertIn(refresh.cli_command("capture_sidebar"), step)
        self.assertNotIn("{", step)


class TestRoundWithSnapshotExit5(trp.Harness):
    """Whole rounds (fake tool runner of test_refresh_pause): snapshot.py exits 5 / 1, a --use-snapshot snapshot of
    another workspace, sidebar evidence of other teamspaces."""

    def round_with_snapshot_rc(self, rc):
        self.tools.snapshot = lambda a: rc
        return self.run_round(use_snapshot=None)

    def failure_note(self, run_id="R1"):
        note = self.vault_note(f"{run_id}-未完成.md")
        self.assertIsNotNone(note)
        self.assert_generated_note_rules(note)
        return note

    def set_snapshot_workspace(self, ws):
        con = sqlite3.connect(self.snap)
        try:
            con.execute("INSERT OR REPLACE INTO meta VALUES('workspace_id', ?)", (ws,))
            con.commit()
        finally:
            con.close()

    def test_exit_5_fails_the_round_with_the_mismatch_help(self):
        rc, st = self.round_with_snapshot_rc(5)
        self.assertEqual((rc, st["result"]), (refresh.EXIT_FAIL, "failed"))
        self.assertEqual(st["error"], MISMATCH_ERROR)
        self.assertEqual(self.tools.names(), ["capture_sidebar.py", "snapshot.py"])   # no assets / export / publish
        self.assertEqual(self.applied, [])
        note = self.failure_note()
        self.assertIn(f"- 原因：{_help('token workspace mismatch')[1]}", note)
        self.assertIn("workspace_id", note)
        self.assertNotIn(_help("snapshot failed")[1], note)
        with open(os.path.join(self.P.logs, "refresh_R1.log"), encoding="utf-8") as fh:
            self.assertEqual(fh.readline().rstrip("\n"), refresh.site_config.describe())   # the log names the site

    def test_exit_1_keeps_the_generic_snapshot_failure(self):
        rc, st = self.round_with_snapshot_rc(1)
        self.assertEqual((rc, st["result"], st["error"]), (refresh.EXIT_FAIL, "failed", "snapshot failed"))
        self.assertIn(_help("snapshot failed")[1], self.vault_note("R1-未完成.md"))

    def test_use_snapshot_of_another_workspace_is_refused_before_anything_runs(self):
        self.set_snapshot_workspace(OTHER_WS)
        rc, st = self.run_round()
        self.assertEqual((rc, st["result"]), (refresh.EXIT_FAIL, "failed"))
        self.assertTrue(st["error"].startswith(f"snapshot failed: token workspace mismatch ({OTHER_WS}): "), st["error"])
        self.assertIn(f"config/site.json workspace_id {refresh.site_config.WORKSPACE_ID}", st["error"])
        self.assertEqual(self.tools.calls, [])                          # no export, verify or publish
        self.assertEqual(self.applied, [])
        self.assertFalse(os.path.exists(self.P.last_published_json))
        note = self.failure_note()
        self.assertIn(f"- 原因：{_help('token workspace mismatch')[1]}", note)
        self.assertNotIn(_help("--use-snapshot refused")[1], note)

    def test_use_snapshot_of_the_sites_workspace_is_published(self):
        self.set_snapshot_workspace(refresh.site_config.WORKSPACE_ID)
        rc, st = self.run_round()
        self.assertEqual((rc, st["result"]), (0, "published"), st.get("error"))
        self.assertIn("export_obsidian.py", self.tools.names())

    def test_capture_round_with_roots_outside_the_site_teamspaces_stops_before_any_notion_read(self):
        self.sidebar_roots = self.sidebar_roots + [{"id": trp.uid(77), "title": "Z", "teamspace": "Elsewhere",
                                                    "teamspace_order": 9, "root_order": 1}]
        reads = []
        rc, st = self.run_round(use_snapshot=None, client_factory=lambda P: reads.append(P))
        self.assertEqual((rc, st["result"]), (refresh.EXIT_FAIL, "failed"))
        self.assertTrue(st["error"].startswith("sidebar teamspaces differ from config/site.json: "), st["error"])
        self.assertIn("roots outside site.json: ['Elsewhere']", st["error"])
        self.assertEqual(self.tools.names(), ["capture_sidebar.py"])    # no snapshot crawl
        self.assertEqual(reads, [])                                     # no Notion client was made
        why, _step = refresh.explain_failure(st)
        self.assertTrue(why.startswith("侧栏证据里的团队协作区与 config/site.json 的 teamspaces 不一致（"), why)
        self.assertIn(f"- 原因：{why}", self.failure_note())

    def test_use_snapshot_with_a_sidebar_of_other_teamspaces_is_refused(self):
        sidebar = os.path.join(self.tmp, "sidebar_other.json")
        trp.jdump({"order_match": True, "teamspace_order_required": ["Team Z"], "roots": []}, sidebar)
        rc, st = self.run_round(sidebar=sidebar)
        self.assertEqual((rc, st["result"]), (refresh.EXIT_FAIL, "failed"))
        self.assertTrue(st["error"].startswith("sidebar teamspaces differ from config/site.json: sidebar_other.json "
                                               "was made for ['Team Z']"), st["error"])
        self.assertEqual(self.tools.calls, [])
        self.assertIn("侧栏证据里的团队协作区与 config/site.json 的 teamspaces 不一致", self.failure_note())

    def test_use_snapshot_whose_roots_name_another_teamspace_is_refused(self):
        roots = trp.jload(self.snap + ".roots.json")
        roots[0]["teamspace"] = "Elsewhere"
        trp.jdump(roots, self.snap + ".roots.json")
        rc, st = self.run_round()
        self.assertEqual((rc, st["result"]), (refresh.EXIT_FAIL, "failed"))
        self.assertIn("roots outside site.json: ['Elsewhere']", st["error"])
        self.assertTrue(st["error"].startswith("sidebar teamspaces differ from config/site.json: "
                                               "sidebar_from_snapshot.json was made for "), st["error"])
        self.assertEqual(self.tools.calls, [])


class TestRealpathComparisons(unittest.TestCase):
    """--allow-other-vault and the production defaults compare realpaths (a symlinked parent is the same place)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="site-realpath-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.real = os.path.join(self.tmp, "real")
        os.makedirs(os.path.join(self.real, "My Vault"))
        os.makedirs(os.path.join(self.real, "My Vault2"))
        self.link = os.path.join(self.tmp, "link")
        os.symlink(self.real, self.link)               # a symlinked PARENT (e.g. /home/u/Obsidian -> /data/Obsidian)
        self.real_v, self.link_v = os.path.join(self.real, "My Vault"), os.path.join(self.link, "My Vault")

    def args(self, configured, given):
        with mock.patch.object(refresh, "VAULT", configured):
            P = refresh.Paths(os.path.join(self.tmp, "work"), given)
            return refresh.Round(P, None, None, None, None).publish_args("R1", "holds.json", "ovr.json", "rep")

    def test_publish_args(self):
        real_v, link_v = self.real_v, self.link_v
        for configured, given, other in ((real_v, real_v, False), (real_v, link_v, False), (link_v, real_v, False),
                                         (link_v, link_v, False), (real_v, real_v + "/", False),
                                         (real_v, os.path.join(self.real, "My Vault2"), True),
                                         (real_v, os.path.join(self.tmp, "elsewhere"), True)):
            with self.subTest(configured=configured, given=given):
                a = self.args(configured, given)
                self.assertEqual("--allow-other-vault" in a, other, a)
                self.assertEqual(a[a.index("--vault") + 1], os.path.abspath(given))   # passed on as given

    def dispatch(self, configured, given, allow=False):
        """refresh._dispatch up to its next check (--sidebar without --use-snapshot): nothing else runs."""
        a = argparse.Namespace(vault=given, allow_other_vault=allow, sidebar="sidebar.json", use_snapshot=None)
        err = io.StringIO()
        with mock.patch.object(refresh, "VAULT", configured), contextlib.redirect_stderr(err):
            rc = refresh._dispatch(a)
        self.assertEqual(rc, refresh.EXIT_FAIL)
        text = err.getvalue()
        accepted = "ABORT: --sidebar only with --use-snapshot" in text
        self.assertNotEqual(accepted, "ABORT: vault must be " in text, text)
        return accepted

    def test_dispatch_accepts_the_configured_vault_through_a_symlinked_parent(self):
        real_v, link_v = self.real_v, self.link_v
        for configured, given in ((real_v, link_v), (link_v, real_v), (real_v, real_v + "/"), (link_v, None),
                                  (real_v, os.path.join(self.link, "My Vault", "..", "My Vault"))):
            with self.subTest(configured=configured, given=given):
                self.assertTrue(self.dispatch(configured, given))
        for given in (os.path.join(self.real, "My Vault2"), os.path.join(self.link, "My Vault2"),
                      os.path.join(self.tmp, "elsewhere")):
            with self.subTest(other=given):
                self.assertFalse(self.dispatch(real_v, given))
                self.assertTrue(self.dispatch(real_v, given, allow=True))

    def test_writeback_paths_and_wb_apply_paths_take_the_prod_vault_for_a_symlinked_prod_work(self):
        import wb_apply
        import writeback
        work_real, work_link = os.path.join(self.real, "work"), os.path.join(self.link, "work")
        os.makedirs(work_real)
        given = os.path.join(self.tmp, "given vault")
        with mock.patch.object(writeback, "PROD_WORK", work_real), mock.patch.object(wb_apply, "PROD_WORK", work_real), \
                mock.patch.object(writeback.wb_common, "PROD_VAULT", self.real_v):
            for work, expected in ((work_real, self.real_v), (work_link, self.real_v), (work_real + "/", self.real_v),
                                   (os.path.join(self.link, "work", "..", "work"), self.real_v),
                                   (os.path.join(self.real, "work2"), None), (self.real, None)):
                with self.subTest(work=work):
                    self.assertEqual(writeback._paths(argparse.Namespace(work=work, vault=None)).vault, expected)
                    self.assertEqual(wb_apply.Paths(work=work).vault, expected)
            self.assertEqual(writeback._paths(argparse.Namespace(work=work_link, vault=given)).vault, given)
            self.assertEqual(wb_apply.Paths(work=work_link, vault=given).vault, given)
        with mock.patch.object(writeback, "PROD_WORK", work_link), mock.patch.object(writeback.wb_common, "PROD_VAULT",
                                                                                     self.real_v):
            self.assertEqual(writeback._paths(argparse.Namespace(work=work_real, vault=None)).vault, self.real_v)

    def test_publish_vault_and_rollback_accept_a_symlinked_parent(self):
        import publish_vault
        import rollback
        expected = os.path.join(self.real, "Missing Vault")      # absent: the run stops right after the vault test
        via_link = os.path.join(self.link, "Missing Vault")
        elsewhere = os.path.join(self.tmp, "elsewhere")
        journal = os.path.join(self.tmp, "absent_journal.jsonl")
        with mock.patch.object(publish_vault, "EXPECTED_VAULT", expected):
            with self.assertRaisesRegex(SystemExit, r"^ABORT: vault root missing or a symlink$"):  # vault test passed
                publish_vault.main(["--run-id", "R1", "--vault", via_link])
            with self.assertRaisesRegex(SystemExit, r"^ABORT: vault must be "):
                publish_vault.main(["--run-id", "R1", "--vault", elsewhere])
        with mock.patch.object(rollback, "EXPECTED_VAULT", expected):
            with self.assertRaises(FileNotFoundError):                                  # vault test passed
                rollback.main(["--run-id", "R1", "--vault", via_link, "--journal", journal])
            with self.assertRaisesRegex(SystemExit, r"^ABORT: vault must be "):
                rollback.main(["--run-id", "R1", "--vault", elsewhere, "--journal", journal])


# ====================================================================================== f. capture_sidebar in node
NODE_DOM_EXACT = trp.NODE_DOM.split("const TS = %TS%;")[0] + r"""
// header rows in English; every row also holds a bare "Open" and "More" button (role=button + aria-expanded and
// NO aria-haspopup, so only labelFits keeps them out). sibling: the toggle is a button next to them, labelled
// with t.toggle (null = no toggle at all); nested: the header row itself is the toggle and shows the name.
const TS = %TS%; let k = 100;
for (const t of TS) {
  const wrap = new El('div'), row = new El('div'), kids = new El('div');
  const bare = label => new El('div', {role: 'button', 'aria-expanded': 'false', 'aria-label': label});
  const add = new El('div', {role: 'button', 'aria-expanded': 'false', 'aria-haspopup': 'dialog', 'aria-label': 'Add to ' + t.name});
  const settings = new El('div', {role: 'button', 'aria-expanded': 'false', 'aria-haspopup': 'dialog', 'aria-label': 'Teamspace settings and members...'});
  let toggle = null;
  if (t.layout === 'nested') {
    toggle = new El('div', {role: 'button', 'aria-expanded': 'false'}, t.toggle);
    const inner = new El('div'); inner.append(bare('Open'), bare('More'), add, settings); toggle.append(inner); row.append(toggle);
  } else {
    row.append(bare('Open'), bare('More'));
    if (t.toggle) { toggle = new El('div', {role: 'button', 'aria-expanded': 'false', 'aria-label': t.toggle}); row.append(toggle); }
    row.append(add, settings);
  }
  wrap.append(row, kids); tsRoot.append(wrap);
  const pages = []; for (let i = 0; i < t.n; i++) pages.push([t.name + ' root ' + i, hex(k++)]);
  if (toggle) toggle.onclick = () => { const open = toggle.getAttribute('aria-expanded') !== 'true';
    toggle.setAttribute('aria-expanded', open ? 'true' : 'false'); kids.children = [];
    if (open) for (const [title, id] of pages) kids.append(treeitem(title, id)); };
}
nav.append(new El('div', {}, 'Private'), treeitem('Private one', hex(2)));
const rl = readline.createInterface({input: process.stdin});
rl.on('line', line => { const js = JSON.parse(line); let out;
  try { out = {ok: true, r: js === '__CLICKS__' ? JSON.stringify(CLICKS) : eval(js)}; } catch (e) { out = {ok: false, e: String(e)}; }
  process.stdout.write(JSON.stringify(out) + '\n'); });
"""

CAPTURE_IN_NODE = r"""
import json, os, subprocess, sys
sys.path.insert(0, os.getcwd())
import capture_sidebar as cs
node, dom_file, no_toggle = sys.argv[1], sys.argv[2], sys.argv[3]
with open(dom_file, encoding="utf-8") as fh:
    dom = fh.read()
proc = subprocess.Popen([node, "-e", dom], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

def ev(js):
    proc.stdin.write(json.dumps(js) + "\n")
    proc.stdin.flush()
    out = json.loads(proc.stdout.readline())
    if not out["ok"]:
        raise RuntimeError(out.get("e"))
    return out["r"]

class NodeBridge:
    def __call__(self, *a, timeout=None):
        return ""

    def eval_json(self, js):
        raw = ev(js)
        return json.loads(raw), raw

try:
    state0 = json.loads(ev(cs._js(cs.SCAN_JS)))
    scan, extra, raws, actions = cs.capture(NodeBridge(), settle=0, expand_wait=0)
    clicks = json.loads(ev("__CLICKS__"))
    evidence, problems = cs.parse_capture(scan, extra)
    toggle_none = json.loads(ev(cs._js(cs.TOGGLE_JS, NAME=no_toggle, WANT="true")))
    print(json.dumps({"order": cs.ORDER, "skip": cs.SKIP_LABELS, "state0": state0, "actions": actions,
                      "clicks": clicks, "evidence": evidence, "problems": problems, "toggle_none": toggle_none,
                      "clicks_end": json.loads(ev("__CLICKS__")), "state_end": json.loads(ev(cs._js(cs.SCAN_JS)))},
                     ensure_ascii=False))
finally:
    proc.stdin.close()
    proc.wait(timeout=10)
    proc.stdout.close()
"""


@unittest.skipUnless(NODE, "node not installed")
class TestCaptureSidebarExactNameInNode(unittest.TestCase):
    """The real SCAN_JS / TOGGLE_JS (child with a custom site file) on a mock DOM: a teamspace whose header shows
    its own name is found even when the name starts with a SKIP label ("Open", "More"); a bare "Open" / "More" button
    is never chosen, not even for a teamspace without any other toggle."""

    TS = [{"name": "Open Source", "toggle": "Open Source", "layout": "sibling", "n": 2},
          {"name": "More Ideas", "toggle": "More Ideas", "layout": "nested", "n": 1},
          {"name": "Open Lab", "toggle": None, "layout": "sibling", "n": 1},
          {"name": "Ops Notes", "toggle": "O", "layout": "sibling", "n": 1}]

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="site-node-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        home = os.path.join(cls.tmp, "home")
        os.makedirs(home)
        names = [t["name"] for t in cls.TS]
        site = write_json(os.path.join(cls.tmp, "cfg", "site.json"),
                          required_site(cls.tmp, teamspaces=names, nmig_path=REPO_NMIG))   # default UI labels
        dom = os.path.join(cls.tmp, "dom.js")
        with open(dom, "w", encoding="utf-8") as fh:
            fh.write(NODE_DOM_EXACT.replace("%TS%", json.dumps(cls.TS, ensure_ascii=False)))
        cls.proc = run_child(CAPTURE_IN_NODE, child_env(home, site), NODE, dom, "Open Lab", timeout=120)
        cls.v = json.loads(cls.proc.stdout) if cls.proc.returncode == 0 else None

    def setUp(self):
        if self.v is None:
            self.fail(f"child exit {self.proc.returncode}:\n{self.proc.stderr[-3000:]}")

    def test_the_site_file_is_in_effect(self):
        self.assertEqual(self.v["order"], [t["name"] for t in self.TS])
        self.assertTrue({"Open", "More"} <= set(self.v["skip"]), self.v["skip"])

    def test_exact_names_are_found_and_bare_buttons_never_chosen(self):
        state0 = {t["name"]: t for t in self.v["state0"]["teamspaces"]}
        self.assertEqual([t["name"] for t in self.v["state0"]["teamspaces"]], [t["name"] for t in self.TS])
        self.assertEqual({n: (t["toggle_found"], t["label"]) for n, t in state0.items()},
                         {"Open Source": (True, "Open Source"), "More Ideas": (True, "More Ideas"),
                          "Open Lab": (False, None), "Ops Notes": (True, "O")})
        self.assertEqual(self.v["clicks"], ["Open Source", "Open Source", "More Ideas", "More Ideas", "O", "O"])
        self.assertEqual([(a["teamspace"], a["action"]) for a in self.v["actions"]],
                         [("Open Source", "expand"), ("Open Source", "collapse"), ("More Ideas", "expand"),
                          ("More Ideas", "collapse"), ("Ops Notes", "expand"), ("Ops Notes", "collapse")])

    def test_no_toggle_means_no_click(self):
        self.assertEqual(self.v["toggle_none"], {"found": False})
        self.assertEqual(self.v["clicks_end"], self.v["clicks"])                    # TOGGLE_JS clicked nothing
        for bare in ("Open", "More"):
            self.assertNotIn(bare, self.v["clicks_end"])

    def test_evidence(self):
        ev = self.v["evidence"]
        self.assertEqual(self.v["problems"], ["teamspace Open Lab: expand toggle not identified (nothing clicked), "
                                              "no root rendered"])
        self.assertFalse(ev["order_match"])
        self.assertEqual(ev["roots_per_teamspace"], {"Open Source": 2, "More Ideas": 1, "Open Lab": 0, "Ops Notes": 1})
        self.assertEqual([r["title"] for r in ev["roots"]],
                         ["Open Source root 0", "Open Source root 1", "More Ideas root 0", "Ops Notes root 0"])
        self.assertEqual([o["title"] for o in ev["out_of_scope_top_level"]], ["Private one"])
        self.assertEqual({t["expanded"] for t in self.v["state_end"]["teamspaces"] if t["toggle_found"]}, {"false"})


# ====================================================================================== g. verify_vault
class TestVerifierRowPropKeys(unittest.TestCase):
    """row_prop_keys accepts prop_<name> for every property name the exporter writes with the prefix."""

    def test_exporter_prefixed_names(self):
        import verify_vault as vv
        for name in ("Tag", "tag", "TAG", "Alias", "alias", "cssclass", "CssClass", "Tags", "Aliases", "CSSClasses"):
            with self.subTest(name=name):
                self.assertEqual(vv.row_prop_keys(name), [name, "prop_" + name])
        for name in ("tags", "aliases", "cssclasses", "notion_status"):
            with self.subTest(name=name):
                self.assertEqual(vv.row_prop_keys(name), ["prop_" + name])
        for name in ("Label", "Tagline", "Status", "Category"):
            with self.subTest(name=name):
                self.assertEqual(vv.row_prop_keys(name), [name])

    def test_every_key_the_exporter_writes_is_accepted(self):
        import export_obsidian as eo
        import verify_vault as vv
        self.assertEqual({k.casefold() for k in vv.EXPORT_PREFIXED_PROP_KEYS}, set(eo.RESERVED_FM))
        for base in sorted(eo.RESERVED_FM) + ["notion_x", "Label"]:
            for name in (base, base.title(), base.upper()):
                with self.subTest(name=name):
                    written = "prop_" + name if (name.startswith("notion_") or name.lower() in eo.RESERVED_FM) else name
                    self.assertIn(written, vv.row_prop_keys(name))


if __name__ == "__main__":
    unittest.main()
