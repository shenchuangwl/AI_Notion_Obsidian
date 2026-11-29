#!/usr/bin/env python3
"""End-to-end Notion -> Obsidian run for ANOTHER site (config/site.json), on the FAKE Notion.

The tools read the site file when they are imported, so the whole scenario runs in a child process whose
environment names a temp site file (NOTION_OBSIDIAN_SITE_CONFIG = <tmp>/work/config/site.json, i.e. where a deployment
keeps it). The site differs from the built-in defaults in every key the round uses: workspace id (FakeNotion is
started with the same id), label (with a space), three teamspaces (one with a space, one in CJK), and vault /
prod_work / nmig_path inside the temp layout -- so the round runs as that site's PRODUCTION round (vault = the
configured vault, no --allow-other-vault) and nmig is a temp copy of the repo's notion-migration (the default
nmig_path is the repo copy itself, the notion-migration/ next to WORK).

The fixture database has a property named "Tag": the exporter writes it as prop_Tag (export_obsidian.RESERVED_FM)
and the verifier accepts that key (verify_vault.EXPORT_PREFIXED_PROP_KEYS), so C03 / C08 pass.

Harness: test_e2e_writeback.World (FakeNotion on 127.0.0.1, temp WORK with tools copied to WORK/tools, snapshot
crawl with the real snapshot.py code, REAL refresh.run_round with --use-snapshot, the real writeback CLI in-process).
Only __init__ is replaced, because the default World seeds pages into the default teamspaces.

Steps (child): R1 publish -> R2 publish after Notion-side changes -> `writeback plan` (enabling, then after a local
edit in the CJK teamspace). The child writes facts.json; the parent asserts on it. No Notion write is ever sent.

Run (from the repo root):
  python3 -I -B -m unittest discover -s notion-obsidian/tools/tests -p 'test_e2e_other_site.py' -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
REPO_NMIG = os.path.join(os.path.dirname(os.path.dirname(TOOLS)), "notion-migration")
ENV_VAR = "NOTION_OBSIDIAN_SITE_CONFIG"
TASK_DIR = "Notion_Obsidian"
BLOCKING = ["C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "C09", "C10"]  # = refresh.BLOCKING

# the other site (placeholders only)
WS_ID = "5e1f0c3a-7b2d-4c8e-9a61-0d2b4f6e8a10"
LABEL = "My Workspace"
TEAMSPACES = ["Team A", "研发文档", "Ops"]
INDEX = f"{TASK_DIR}/{LABEL} 目录索引.md"
READER = "My Reader"
SESSION = "other_site_sidebar"


def site_file(tmp):
    """The site.json of the other site for the temp layout <tmp>/work (WORK) and <tmp>/vault."""
    return {
        "_comment": "another site (test placeholders)",
        "workspace_id": WS_ID.replace("-", "").upper(),          # normalised by site_config
        "workspace_label": LABEL,
        "teamspaces": TEAMSPACES,
        "sidebar_start_url": "https://app.notion.com/p/" + "0" * 31 + "1",
        "opencli_session": SESSION,
        "vault": os.path.join(tmp, "vault"),
        "prod_work": os.path.join(tmp, "work"),
        "nmig_path": nmig_copy(tmp),
        "read_connection_name": READER,
    }


def nmig_copy(tmp):
    """Where the parent copies the repo's notion-migration for the site's nmig_path."""
    return os.path.join(tmp, "nmig", "notion-migration")


# ============================================================================================ child side
def child_main(tmp):
    """Runs in the child (site file in effect). Writes <tmp>/facts.json."""
    for p in (HERE, TOOLS):
        if p not in sys.path:
            sys.path.insert(0, p)
    import logging
    import sqlite3

    import test_e2e_writeback as e2e
    from test_e2e_writeback import blk, rt
    import refresh
    import site_config
    import verify_vault as vv
    from fake_notion import FakeNotion
    from rate_gate import RateGate
    from readonly_client import make_read_client

    for n in e2e.QUIET:
        logging.getLogger(n).setLevel(logging.CRITICAL)

    class OtherSiteWorld(e2e.World):
        """World of test_e2e_writeback with the other site's teamspaces and its configured WORK / vault."""

        def __init__(self, tmp):  # noqa: C901 - mirrors World.__init__ (fixture data differs)
            self.tmp = tmp
            self.fake = None
            self._children = []
            self.work, self.vault = site_config.PROD_WORK, site_config.VAULT
            os.makedirs(os.path.join(self.work, "tools"))
            for f in os.listdir(TOOLS):
                if f.endswith(".py"):
                    shutil.copy2(os.path.join(TOOLS, f), os.path.join(self.work, "tools", f))
            self.P = refresh.Paths(self.work, self.vault)
            for d in (self.P.state, self.P.reports, self.P.staging, self.P.snapshots, self.P.logs, self.P.evidence,
                      self.P.approvals, os.path.dirname(self.P.config), os.path.join(self.work, "backup"),
                      os.path.join(self.work, "blobs", "tmp")):
                os.makedirs(d, exist_ok=True)
            os.makedirs(self.vault)
            for ts in vv.SPEC_TEAMSPACES:
                os.makedirs(os.path.join(self.vault, ts))
            with open(os.path.join(self.P.approvals, refresh.STANDING_APPROVAL), "w", encoding="utf-8") as fh:
                fh.write("# standing approval (e2e test, other site)\n")
            self.blobs = os.path.join(self.work, "blobs")
            self.fake = FakeNotion(workspace_id=WS_ID, tokens={
                "ro": {"caps": {"read", "user_info"}, "roots": {"*"}, "secret": "tok-ro-e2e-site"},
                "wb": {"caps": {"read", "update", "insert"}, "roots": {"*"}, "secret": "tok-wb-e2e-site"}})
            self.base = self.fake.start()
            self.fake.add_user("Owner")
            f = self.fake
            # Team A: a folder note with a child page and a mention of the CJK teamspace's root
            self.a_home = f.add_page("Alpha Home", children=[blk("heading_1", rt("Alpha 标题")),
                                                              blk("paragraph", rt("Alpha 正文第一段。"))])
            self.a_child = f.add_page("Alpha Child", parent=self.a_home,
                                      children=[blk("paragraph", rt("Alpha 子页面正文"))])
            # 研发文档: a folder note with a child page (code block)
            self.d_root = f.add_page("设计说明", children=[blk("paragraph", rt("设计说明正文。")),
                                                         blk("bulleted_list_item", rt("要点一")),
                                                         blk("bulleted_list_item", rt("要点二"))])
            self.d_child = f.add_page("接口 草案", parent=self.d_root,
                                      children=[blk("paragraph", rt("接口草案第一段。")),
                                                blk("code", rt("GET /v1/items"), language="shell")])
            f.add_blocks(self.a_home, [{"type": "paragraph", "paragraph": {"rich_text": [
                rt("参见 "), {"type": "mention", "mention": {"type": "page", "page": {"id": self.d_root}}}]}}])
            # Ops: a page with a to-do and an inline database with two rows; the property "Tag" is exported as
            # prop_Tag (Obsidian reads tag / tags as note tags), which C03 / C08 must accept
            self.o_root = f.add_page("Runbook", children=[blk("to_do", rt("检查备份"), checked=False)])
            self.o_db, self.o_ds = f.add_database(self.o_root, "Tasks", {
                "Name": "title", "Tag": {"type": "select", "options": ["a", "b"]}})
            self.o_r1 = f.add_row(self.o_ds, "Task 1", {"Tag": {"select": {"name": "a"}}},
                                  children=[blk("paragraph", rt("Task 1 正文"))])
            self.o_r2 = f.add_row(self.o_ds, "Task 2", {"Tag": {"select": {"name": "b"}}})
            self.gate = RateGate(os.path.join(self.tmp, "gate.json"), total_rps=1000, burst=1000)
            self.rc = make_read_client(base_url=self.base, token=self.fake.secret("ro"), rate=None, gate=self.gate,
                                       sleep=lambda s: None)
            self.roots_in = [
                {"id": self.a_home, "title": "Alpha Home", "teamspace": TEAMSPACES[0], "teamspace_order": 1,
                 "root_order": 1},
                {"id": self.d_root, "title": "设计说明", "teamspace": TEAMSPACES[1], "teamspace_order": 2,
                 "root_order": 1},
                {"id": self.o_root, "title": "Runbook", "teamspace": TEAMSPACES[2], "teamspace_order": 3,
                 "root_order": 1}]
            self.sidebar = os.path.join(self.tmp, "sidebar.json")
            with open(self.sidebar, "w", encoding="utf-8") as fh:
                json.dump({"teamspace_order_required": list(vv.SPEC_TEAMSPACES), "roots": self.roots_in,
                           "order_match": True}, fh, ensure_ascii=False)
            self.cfg = {"mode": "full", "read_integration_readonly_confirmed_at": "2026-11-17T18:30+07:00",
                        "whitelist_page_ids": [self.a_home, self.a_child, self.d_root, self.d_child, self.o_root],
                        "rate_limit_total_rps": 3.0, "source_change_pause_ratio": 1.0}
            self.write_cfg()
            self.read_token_file = os.path.join(self.tmp, "ro.env")
            with open(self.read_token_file, "w", encoding="utf-8") as fh:
                fh.write("NOTION_TARGET_TOKEN=" + self.fake.secret("ro") + "\n")
            tokdir = os.path.join(self.tmp, "tok")
            os.makedirs(tokdir, mode=0o700)
            os.chmod(tokdir, 0o700)
            self.token_file = os.path.join(tokdir, "writeback.env")
            with open(self.token_file, "w", encoding="utf-8") as fh:
                fh.write("NOTION_WRITEBACK_TOKEN=" + self.fake.secret("wb") + "\n")
            os.chmod(self.token_file, 0o600)
            self.argv = ["--work", self.work, "--vault", self.vault, "--base-url", self.base,
                         "--read-token-file", self.read_token_file, "--token-file", self.token_file]
            self._snap_n = 0

        def rel_of(self, nid):
            if not os.path.exists(self.P.export_db):
                return None
            con = sqlite3.connect(f"file:{self.P.export_db}?mode=ro", uri=True)
            try:
                row = con.execute("SELECT rel_path FROM published_files WHERE notion_id=? AND status='active'",
                                  (nid,)).fetchone()
            except sqlite3.OperationalError:            # a round that failed before publishing anything
                row = None
            finally:
                con.close()
            return row[0] if row else None

        def top(self):
            return sorted(n for n in os.listdir(self.vault) if not n.startswith("."))

        def text(self, rel):
            return self.read(rel) if rel and os.path.isfile(self.path(rel)) else None

    facts = {"site": {"source": site_config.SOURCE, "workspace_id": site_config.WORKSPACE_ID,
                      "teamspaces": list(site_config.TEAMSPACES), "vault": site_config.VAULT,
                      "prod_work": site_config.PROD_WORK, "refresh_vault": refresh.VAULT,
                      "nmig_file": sys.modules["nmig"].__file__}}
    w = OtherSiteWorld(tmp)
    ids = {"a_home": w.a_home, "a_child": w.a_child, "d_root": w.d_root, "d_child": w.d_child,
           "o_root": w.o_root, "o_db": w.o_db, "o_r1": w.o_r1, "o_r2": w.o_r2}
    try:
        def publish_calls(log_lines):
            """The publish_vault.py command lines of the round (Runner logs every '$ argv'; no spaces in tmp)."""
            return [ln.split()[1:] for ln in log_lines if ln.startswith("$ ") and "publish_vault.py" in ln]

        def round_facts(run_id):
            rc, st = w.refresh(run_id)
            with open(os.path.join(w.P.logs, f"refresh_{run_id}.log"), encoding="utf-8") as fh:
                log_lines = fh.read().splitlines()
            plan = refresh.read_json(w.P.report(run_id, "publish_plan.json"), {}) or {}
            return {"rc": rc, "result": st.get("result"), "error": st.get("error"),
                    "verify": st.get("verify"), "post_publish_verify": st.get("post_publish_verify"),
                    "log_first": log_lines[0] if log_lines else None,
                    "publish_args": [a for c in publish_calls(log_lines) for a in c],
                    "ops": sorted({a.get("op") for a in plan.get("actions") or []}),
                    "top": w.top(), "rels": {k: w.rel_of(v) for k, v in ids.items()}}

        facts["R1"] = round_facts("R1")
        if facts["R1"]["result"] != "published":
            return 1
        facts["R1"]["index"] = w.text(INDEX)
        facts["R1"]["readme"] = w.text(f"{TASK_DIR}/README.md")
        facts["R1"]["sortspec"] = w.text(f"{TASK_DIR}/sortspec.md")
        facts["R1"]["notes"] = {k: w.text(r) for k, r in facts["R1"]["rels"].items() if r and r.endswith(".md")}
        # Notion-side changes: a new child page in the CJK teamspace and a new paragraph in Team A
        ids["d_new"] = w.fake.add_page("新增页面", parent=w.d_root, children=[blk("paragraph", rt("R2 新页面正文"))])
        w.fake.add_blocks(w.a_home, [blk("paragraph", rt("R2 新段落。"))])
        facts["R2"] = round_facts("R2")
        if facts["R2"]["result"] != "published":
            return 1
        facts["R2"]["notes"] = {k: w.text(facts["R2"]["rels"][k]) for k in ("a_home", "d_new")}
        facts["R2"]["index"] = w.text(INDEX)
        # write-back plan (read-only): enabling plan on the clean vault, then a local edit in the CJK teamspace
        rc, out, err = w.main("plan")
        facts["plan1"] = {"rc": rc, "out": out[-3000:], "err": err[-3000:]}
        rel = facts["R2"]["rels"]["d_child"]
        w.edit(rel, "接口草案第一段。", "接口草案第一段（已在 Obsidian 中修改）。")
        rc, out, err = w.main("status")
        facts["status"] = {"rc": rc, "out": out[-3000:], "err": err[-3000:]}
        try:
            pid, _sha12, out = w.make_plan()
            plan, _ = w.plan_obj(pid)
            facts["plan2"] = {"pid": pid, "items": [
                {"category": it["category"], "rel_path": it.get("rel_path"), "notion_id": it.get("notion_id"),
                 "ops": [o["op"] for o in it.get("ops") or []], "executable": it.get("executable")}
                for it in plan["items"]], "refused": plan.get("refused"), "out": out[-3000:]}
        except AssertionError as e:
            facts["plan2"] = {"error": str(e)[-3000:]}
    finally:
        facts["ids"] = ids
        facts["writes"] = w.writes()
        facts["tokens_seen"] = sorted({str(r.get("token")) for r in w.fake.requests})
        with open(os.path.join(tmp, "facts.json"), "w", encoding="utf-8") as fh:
            json.dump(facts, fh, ensure_ascii=False, indent=1, default=str)
        if w.fake is not None:
            w.fake.stop()                                   # the parent removes <tmp>
    return 0


# ============================================================================================ parent side
class TestOtherSiteEndToEnd(unittest.TestCase):
    """One child run; every assertion reads its facts.json."""

    F = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="site-e2e-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cfg_dir = os.path.join(cls.tmp, "work", "config")
        os.makedirs(cfg_dir)
        cls.site_path = os.path.join(cfg_dir, "site.json")       # where a deployment keeps it (WORK/config)
        with open(cls.site_path, "w", encoding="utf-8") as fh:
            json.dump(site_file(cls.tmp), fh, ensure_ascii=False, indent=1)
        shutil.copytree(REPO_NMIG, nmig_copy(cls.tmp), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        home = os.path.join(cls.tmp, "home")
        os.makedirs(home)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "LANG": "C.UTF-8",
               "TMPDIR": os.environ.get("TMPDIR") or tempfile.gettempdir(), ENV_VAR: cls.site_path,
               # never a real token file or the real API: no dotenv, any https:// request hits a closed port
               "NOTION_MIGRATE_ENV_FILE": os.path.join(cls.tmp, "absent.env"),
               "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
               "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        cls.proc = subprocess.run([sys.executable, "-I", "-B", os.path.abspath(__file__), "--child", cls.tmp],
                                  cwd=TOOLS, env=env, capture_output=True, text=True, timeout=600)
        facts = os.path.join(cls.tmp, "facts.json")
        if os.path.exists(facts):
            with open(facts, encoding="utf-8") as fh:
                cls.F = json.load(fh)

    def setUp(self):
        if self.F is None:
            self.fail(f"child wrote no facts (exit {self.proc.returncode}):\n{self.proc.stderr[-4000:]}")

    def ctx(self):
        return f"\nchild exit {self.proc.returncode}; stderr tail:\n{self.proc.stderr[-2500:]}"

    # ------------------------------------------------------------------------------------------ site
    def test_00_child_ran_cleanly_under_the_site_file(self):
        self.assertEqual(self.proc.returncode, 0, self.ctx())
        s = self.F["site"]
        self.assertEqual(s["source"], self.site_path)
        self.assertEqual(s["workspace_id"], WS_ID)                     # undashed upper case -> dashed lower case
        self.assertEqual(s["teamspaces"], TEAMSPACES)
        self.assertEqual((s["vault"], s["prod_work"]),
                         (os.path.join(self.tmp, "vault"), os.path.join(self.tmp, "work")))
        self.assertEqual(s["refresh_vault"], s["vault"])
        self.assertTrue(os.path.abspath(s["nmig_file"]).startswith(nmig_copy(self.tmp) + os.sep), s["nmig_file"])

    # ------------------------------------------------------------------------------------------ R1
    def test_r1_published_and_verified(self):
        r = self.F["R1"]
        self.assertEqual((r["rc"], r["result"]), (0, "published"), f"{r['error']}{self.ctx()}")
        for kind in ("verify", "post_publish_verify"):
            self.assertIsInstance(r[kind], dict, kind)
            self.assertEqual({c: r[kind].get(c) for c in BLOCKING}, {c: "PASS" for c in BLOCKING}, kind)
        self.assertIn("ADD", r["ops"])
        self.assertTrue(r["log_first"].startswith(f"site config: {self.site_path} (sha256 "), r["log_first"])

    def test_r1_is_the_sites_production_round(self):
        """vault == the configured vault: publish_vault runs without --allow-other-vault (realpath test passed)."""
        r = self.F["R1"]
        self.assertTrue(r["publish_args"], "no publish_vault.py call logged")
        self.assertNotIn("--allow-other-vault", r["publish_args"])
        self.assertIn(os.path.join(self.tmp, "vault"), r["publish_args"])

    def test_r1_vault_layout(self):
        r = self.F["R1"]
        self.assertEqual(r["top"], sorted(TEAMSPACES + [TASK_DIR]))
        rels = r["rels"]
        for key, ts in (("a_home", 0), ("a_child", 0), ("d_root", 1), ("d_child", 1), ("o_root", 2), ("o_db", 2),
                        ("o_r1", 2), ("o_r2", 2)):
            self.assertIsNotNone(rels[key], key)
            self.assertEqual(rels[key].split("/")[0], TEAMSPACES[ts], (key, rels[key]))
        self.assertEqual(rels["d_child"], f"{TEAMSPACES[1]}/设计说明/接口 草案.md")
        notes = r["notes"]
        self.assertIn("Alpha 正文第一段。", notes["a_home"])
        self.assertIn(f"[[{rels['d_root'][:-3]}|设计说明]]", notes["a_home"])     # link across teamspaces
        self.assertIn("```shell\nGET /v1/items\n```", notes["d_child"])
        for key, ts in (("a_home", 0), ("d_child", 1), ("o_r1", 2)):
            self.assertIn(f"\nnotion_teamspace: {TEAMSPACES[ts]}\n", notes[key], key)

    def test_r1_index_and_readme_are_the_sites(self):
        r = self.F["R1"]
        idx = r["index"]
        self.assertIsNotNone(idx, f"{INDEX} missing")
        self.assertIn(f"# {LABEL} 目录索引", idx)
        heads = [ln[3:] for ln in idx.splitlines() if ln.startswith("## ")]
        self.assertEqual(heads, TEAMSPACES)                              # sidebar order
        for key in ("a_home", "d_root", "d_child", "o_root"):
            self.assertIn(f"[[{r['rels'][key][:-3]}|", idx, key)
        readme = r["readme"]
        self.assertIsNotNone(readme)
        self.assertIn(f"本库由 Notion 工作区 {LABEL} 的 {len(TEAMSPACES)} 个团队协作区导出生成（{'、'.join(TEAMSPACES)}）。",
                      readme)
        self.assertIn(f"`{LABEL} 目录索引`", readme)
        self.assertIn(f"`{os.path.join(self.tmp, 'work')}/`", readme)
        self.assertIn("本文件由导出器生成", readme)
        ss = r["sortspec"]
        self.assertIsNotNone(ss)
        for ts in TEAMSPACES:
            self.assertIn(ts, ss)

    def test_r1_row_property_named_tag(self):
        """Database property "Tag": frontmatter key prop_Tag (no bare Tag key) and C03 / C08 PASS in every verify."""
        r = self.F["R1"]
        for key, value in (("o_r1", "a"), ("o_r2", "b")):
            note = r["notes"][key]
            self.assertTrue(note.startswith("---\n"), note[:80])
            fm = note.split("\n---\n", 1)[0]
            self.assertRegex(fm, rf'(?m)^prop_Tag: "?{value}"?$', key)
            self.assertNotRegex(fm, r"(?mi)^tags?:", key)
        for rnd in ("R1", "R2"):
            for kind in ("verify", "post_publish_verify"):
                got = {c: (self.F[rnd][kind] or {}).get(c) for c in ("C03", "C08")}
                self.assertEqual(got, {"C03": "PASS", "C08": "PASS"}, (rnd, kind))

    # ------------------------------------------------------------------------------------------ R2
    def test_r2_incremental_round_publishes_notion_changes(self):
        r = self.F["R2"]
        self.assertEqual((r["rc"], r["result"]), (0, "published"), f"{r['error']}{self.ctx()}")
        for kind in ("verify", "post_publish_verify"):
            self.assertEqual({c: (r[kind] or {}).get(c) for c in BLOCKING}, {c: "PASS" for c in BLOCKING}, kind)
        self.assertEqual(r["top"], sorted(TEAMSPACES + [TASK_DIR]))
        self.assertEqual(r["rels"]["d_new"], f"{TEAMSPACES[1]}/设计说明/新增页面.md")
        self.assertIn("R2 新页面正文", r["notes"]["d_new"])
        self.assertIn("R2 新段落。", r["notes"]["a_home"])
        self.assertIn(f"[[{r['rels']['d_new'][:-3]}|", r["index"])

    # ------------------------------------------------------------------------------------------ write-back plan
    def test_writeback_plan_sees_the_sites_teamspaces(self):
        p1 = self.F["plan1"]
        self.assertEqual(p1["rc"], 0, p1["out"] + p1["err"])
        self.assertIn("可执行 0", p1["out"])
        st = self.F["status"]
        self.assertEqual(st["rc"], 0, st["err"])
        rel = self.F["R2"]["rels"]["d_child"]
        self.assertIn(rel, st["out"])
        p2 = self.F["plan2"]
        self.assertNotIn("error", p2, p2.get("error"))
        got = [(it["category"], it["rel_path"], it["ops"], it["executable"]) for it in p2["items"]]
        self.assertEqual(got, [("M", rel, ["UPDATE"], True)], p2["out"])
        self.assertEqual(p2["items"][0]["notion_id"], self.F["ids"]["d_child"])
        self.assertEqual(p2["refused"], [])

    def test_no_notion_write_and_fake_tokens_only(self):
        self.assertEqual(self.F["writes"], [])
        self.assertTrue(set(self.F["tokens_seen"]) <= {"ro", "wb"}, self.F["tokens_seen"])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        sys.exit(child_main(sys.argv[2]))
    unittest.main()
