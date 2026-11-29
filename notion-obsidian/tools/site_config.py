"""Site configuration: which Notion workspace, teamspaces and paths this deployment serves.

Every value has a default equal to the original deployment, so a WORK without a site file behaves exactly as
before (generated vault bytes included). To serve another workspace, or to install somewhere else, copy
examples/site.example.json to WORK/config/site.json and fill it in (docs/deployment/deployment-guide.md, section 2).
A different file can be named with the environment variable NOTION_OBSIDIAN_SITE_CONFIG (an absolute path);
`python3 -I` keeps ordinary environment variables (it only ignores PYTHON*), so the tools started by refresh read
the same file.

Standard library only: snapshot.py, assets_fetch.py and readonly_client.py read NMIG_PATH from here before nmig
can be imported. The file is checked strictly and nothing falls back silently: unknown or duplicate keys, wrong
types, missing required keys, names a vault folder cannot carry (the verify_vault C09 rules) and overlapping paths
are refused, and a broken site file stops every tool with "site config error: ...". A site file must name every
key in REQUIRED (so a partial file can never inherit the original deployment's vault or workspace); the ui_* lists,
opencli_session and nmig_path may be left out. Keys starting with "_" are comments and are ignored.
"""
import hashlib
import json
import os
import re
import unicodedata

WORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_VAR = "NOTION_OBSIDIAN_SITE_CONFIG"
DEFAULT_FILE = os.path.join(WORK, "config", "site.json")
INDEX_SUFFIX = " 目录索引.md"  # Notion_Obsidian/<workspace_label> 目录索引.md

DEFAULTS = {
    # the read token must belong to this workspace (snapshot.py refuses any other)
    "workspace_id": "c893af62-39e0-4e16-bfa8-2ca081395c81",
    # name used in generated files ("<label> 目录索引.md") and messages
    "workspace_label": "Godcreate",
    # synced teamspaces, in Notion sidebar order; each becomes a top-level vault folder
    "teamspaces": ["General", "Quantitative Investing", "x_to_notion", "Godcreate Business", "Godcreate AI工作空间"],
    # any page of the workspace; the sidebar capture opens it to read the sidebar
    "sidebar_start_url": "https://app.notion.com/p/04c0728e322e411f8fb0cf4ee5f9f5df",
    # opencli browser session used by the sidebar capture
    "opencli_session": "nmig_ro_sidebar",
    # Notion UI strings read by the sidebar capture (Chinese + English); extend them for another UI language
    "ui_add_prefixes": ["添加到 ", "Add a page to ", "Add page to ", "Add to "],
    "ui_skip_labels": ["团队协作区设置", "Teamspace settings", "打开", "Open", "更多", "More"],
    "ui_section_labels": ["即将开始的活动", "最近", "团队协作区", "私人", "收藏", "共享",
                          "Upcoming", "Recents", "Teamspaces", "Private", "Favorites", "Shared"],
    "ui_out_of_scope_skip": ["最近", "Recents", "收藏", "Favorites", "即将开始的活动", "Upcoming"],
    # the published vault (must be a real directory, not a symlink)
    "vault": "/data120/Obsidian/Godcreate",
    # the production WORK: only there do write-back tools default to the vault above
    "prod_work": "/data120/Obsidian/notion-obsidian",
    # directory that contains the nmig package: by default the notion-migration/ next to WORK
    # (= /data120/Obsidian/notion-migration for the original WORK, the repository copy for a clone)
    "nmig_path": os.path.join(os.path.dirname(WORK), "notion-migration"),
    # name of the read-only Notion connection, shown in "share this page with ..." hints
    "read_connection_name": "Godcreate",
}
# keys a site file must set: everything that names the workspace, the teamspaces, or a place that gets written
REQUIRED = ("workspace_id", "workspace_label", "teamspaces", "sidebar_start_url", "vault", "prod_work",
            "read_connection_name")

FORBIDDEN_NAME_CHARS = set('\\/:*?"<>|#^[]')  # = verify_vault.FORBIDDEN_NAME_CHARS (C09)
RESERVED_FOLDERS = ("Notion_Obsidian", "_attachments", "_templates")
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_SESSION = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_PATH_KEYS = ("vault", "prod_work", "nmig_path")
_UI_KEYS = ("ui_add_prefixes", "ui_skip_labels", "ui_section_labels", "ui_out_of_scope_skip")


class SiteConfigError(ValueError):
    """The site file is unreadable or invalid."""


def _no_dup_keys(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise SiteConfigError(f"duplicate key {k!r}")
        seen[k] = v
    return seen


def _text(key, v, *, allow_edge_space=False):
    if not isinstance(v, str) or not v.strip():
        raise SiteConfigError(f"{key} must be a non-empty string")
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        raise SiteConfigError(f"{key} is not valid UTF-8 text") from None
    if any(unicodedata.category(c) == "Cc" for c in v):
        raise SiteConfigError(f"{key} must not contain control characters")
    if not allow_edge_space and v != v.strip():
        raise SiteConfigError(f"{key} must not start or end with spaces: {v!r}")
    return v


def name_problems(name):
    """Why `name` cannot be a vault file/folder name: the verify_vault C09 rules (_component_issues)."""
    out = []
    if set(name) & FORBIDDEN_NAME_CHARS:
        out.append("contains " + " ".join(sorted(set(name) & FORBIDDEN_NAME_CHARS)))
    if name != unicodedata.normalize("NFC", name):
        out.append("is not in Unicode NFC form")
    if "%" in name:
        out.append("contains %")
    if "..." in name:
        out.append("contains ...")
    if name != name.strip(" \t"):
        out.append("starts or ends with a space")
    if name.endswith("."):
        out.append("ends with a dot")
    if re.search(r"[ \t]{2,}", name):
        out.append("has two spaces in a row")
    if len(name.encode("utf-8")) > 255:
        out.append("is longer than 255 bytes")
    return out


def _folder_name(key, v, *, file_suffix=""):
    v = _text(key, v)
    probs = name_problems(v + file_suffix)
    if v.startswith("."):
        probs.append("starts with a dot (hidden)")
    if v.casefold() in {r.casefold() for r in RESERVED_FOLDERS}:
        probs.append("is reserved for the tool")
    if probs:
        raise SiteConfigError(f"{key} {v!r} cannot be used as a vault name: {'; '.join(probs)}")
    return v


def normalize_workspace_id(v):
    """Notion workspace id in the dashed lower-case form users/me returns (32 hex digits, dashes optional)."""
    if not isinstance(v, str):
        raise SiteConfigError("workspace_id must be a string")
    s = v.strip().lower().replace("-", "")
    if not _HEX32.match(s):
        raise SiteConfigError(f"workspace_id must be 32 hex digits (dashes optional), got {v!r}")
    return f"{s[:8]}-{s[8:12]}-{s[12:16]}-{s[16:20]}-{s[20:]}"


def _validate(raw):
    out = {}
    for key, v in raw.items():
        if key == "workspace_id":
            out[key] = normalize_workspace_id(v)
        elif key == "workspace_label":
            out[key] = _folder_name(key, v, file_suffix=INDEX_SUFFIX)
        elif key == "teamspaces":
            if not isinstance(v, list) or not v:
                raise SiteConfigError("teamspaces must be a non-empty list of names (Notion sidebar order)")
            names = [_folder_name("teamspaces item", x) for x in v]
            folded = [unicodedata.normalize("NFC", n).casefold() for n in names]
            dups = sorted({n for n, f in zip(names, folded) if folded.count(f) > 1})
            if dups:
                raise SiteConfigError(f"teamspaces has duplicates (case-insensitive): {', '.join(dups)}")
            out[key] = names
        elif key == "sidebar_start_url":
            v = _text(key, v)
            if not v.startswith("https://"):
                raise SiteConfigError("sidebar_start_url must be an https:// link to a page of the workspace")
            out[key] = v
        elif key == "opencli_session":
            if not isinstance(v, str) or not _SESSION.match(v):
                raise SiteConfigError("opencli_session must be 1-64 letters, digits, '_', '-' or '.'")
            out[key] = v
        elif key in _UI_KEYS:
            if not isinstance(v, list) or not v:
                raise SiteConfigError(f"{key} must be a non-empty list of strings")
            out[key] = [_text(f"{key} item", x, allow_edge_space=True) for x in v]
        elif key in _PATH_KEYS:
            v = _text(key, v)
            if not os.path.isabs(v):
                raise SiteConfigError(f"{key} must be an absolute path, got {v!r}")
            out[key] = os.path.normpath(v)
        elif key == "read_connection_name":
            out[key] = _text(key, v)
        else:
            raise SiteConfigError(f"unknown key {key!r} (allowed: {', '.join(DEFAULTS)}; keys starting with '_' are comments)")
    return out


def _check_combination(s):
    """Rules across keys, checked on the merged settings."""
    labels = {x.strip().casefold() for x in s["ui_skip_labels"] + s["ui_section_labels"]}
    clash = [t for t in s["teamspaces"] if t.casefold() in labels]
    if clash:
        raise SiteConfigError(f"teamspaces {', '.join(clash)}: equal to a Notion UI label (ui_skip_labels / "
                              "ui_section_labels), the sidebar capture could not tell them apart")
    real = {k: os.path.realpath(s[k]) for k in _PATH_KEYS}
    for a, b in (("vault", "prod_work"), ("vault", "nmig_path"), ("prod_work", "nmig_path")):
        pa, pb = real[a], real[b]
        if pa == pb or os.path.commonpath([pa, pb]) in (pa, pb):
            raise SiteConfigError(f"{a} and {b} must be separate directories, neither inside the other "
                                  f"({s[a]} / {s[b]})")


def load(path=None, environ=None):
    """(settings, source): settings = DEFAULTS overridden by the site file; source = the file used, or None.

    path given -> that file (must exist); else $NOTION_OBSIDIAN_SITE_CONFIG (an absolute path; the file must
    exist); else WORK/config/site.json when anything exists at that path; else the defaults alone."""
    env = os.environ if environ is None else environ
    if path is None:
        path = env.get(ENV_VAR) or None
        if path is not None:
            if not os.path.isabs(path):
                raise SiteConfigError(f"{ENV_VAR} must be an absolute path, got {path!r}")
            if not os.path.isfile(path):
                raise SiteConfigError(f"{ENV_VAR} names a file that does not exist: {path}")
        else:
            try:  # anything at that path counts: a dangling link, a directory or an unreadable config/ is an error
                os.lstat(DEFAULT_FILE)
            except (FileNotFoundError, NotADirectoryError):
                pass
            except OSError as e:
                raise SiteConfigError(f"{DEFAULT_FILE}: cannot check ({type(e).__name__}: {e})") from None
            else:
                if not os.path.isfile(DEFAULT_FILE):
                    raise SiteConfigError(f"{DEFAULT_FILE} exists but is not a readable regular file")
                path = DEFAULT_FILE
    settings = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    if path is None:
        return settings, None
    path = os.path.abspath(path)
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh, object_pairs_hook=_no_dup_keys)
    except SiteConfigError as e:
        raise SiteConfigError(f"{path}: {e}") from None
    except (OSError, ValueError) as e:
        raise SiteConfigError(f"{path}: cannot read JSON ({type(e).__name__}: {e})") from None
    if not isinstance(raw, dict):
        raise SiteConfigError(f"{path}: the file must hold one JSON object")
    raw = {k: v for k, v in raw.items() if not k.startswith("_")}
    missing = [k for k in REQUIRED if k not in raw]
    try:
        unknown = [k for k in raw if k not in DEFAULTS]
        if unknown:  # first: a misspelt required key would otherwise only show up as "missing"
            raise SiteConfigError(f"unknown key {unknown[0]!r} (allowed: {', '.join(DEFAULTS)}; keys starting with '_' are comments)")
        if missing:
            raise SiteConfigError(f"missing required keys: {', '.join(missing)} (a site file must set all of "
                                  f"{', '.join(REQUIRED)}; see examples/site.example.json)")
        settings.update(_validate(raw))
        _check_combination(settings)
    except SiteConfigError as e:
        raise SiteConfigError(f"{path}: {e}") from None
    return settings, path


try:
    SITE, SOURCE = load()
except SiteConfigError as _e:
    raise SystemExit(f"site config error: {_e}") from None

WORKSPACE_ID = SITE["workspace_id"]
WORKSPACE_LABEL = SITE["workspace_label"]
TEAMSPACES = tuple(SITE["teamspaces"])
SIDEBAR_START_URL = SITE["sidebar_start_url"]
OPENCLI_SESSION = SITE["opencli_session"]
UI_ADD_PREFIXES = tuple(SITE["ui_add_prefixes"])
UI_SKIP_LABELS = tuple(SITE["ui_skip_labels"])
UI_SECTION_LABELS = tuple(SITE["ui_section_labels"])
UI_OUT_OF_SCOPE_SKIP = tuple(SITE["ui_out_of_scope_skip"])
VAULT = SITE["vault"]
PROD_WORK = SITE["prod_work"]
NMIG_PATH = SITE["nmig_path"]
READ_CONNECTION_NAME = SITE["read_connection_name"]
SHA256 = hashlib.sha256(json.dumps(SITE, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def is_default(*keys):
    """True when the given keys (all keys when none are given) still have their default values."""
    return all(SITE[k] == DEFAULTS[k] for k in (keys or DEFAULTS))


def describe():
    """One line for logs: where the settings came from."""
    return f"site config: {SOURCE or 'built-in defaults'} (sha256 {SHA256[:12]})"
