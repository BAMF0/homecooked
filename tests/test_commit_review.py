#!/usr/bin/env python3
"""Tests for commit-review: range parsing, sessions, rendering, export.

Builds a fixture git repo in a temp dir and isolates state/config via
XDG_STATE_HOME / XDG_CONFIG_HOME (must be set before importing the tool,
which resolves those paths at module load).
"""
import importlib.util
from importlib.machinery import SourceFileLoader
import json
import os
import subprocess
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="commit-review-test-")
os.environ["XDG_STATE_HOME"] = os.path.join(TMP, "state")
os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, "config")
# isolate from the user's global gitconfig (core.pager, commit.gpgsign, ...)
os.environ["GIT_CONFIG_GLOBAL"] = "/dev/null"

TOOL_PATH = os.path.join(os.path.dirname(__file__), "..", "tools",
                         "commit-review")
loader = SourceFileLoader("commit_review", os.path.abspath(TOOL_PATH))
spec = importlib.util.spec_from_loader(loader.name, loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)

failures = []


def check(name, cond, extra=""):
    print(("PASS" if cond else "FAIL") + "  " + name +
          ("  " + str(extra) if extra else ""))
    if not cond:
        failures.append(name)


def git(repo, *args):
    subprocess.run(["git", "-C", repo] + list(args), check=True,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)


# --- fixture repo -------------------------------------------------------------
# main:    c1 -- c2 -- c3
#                    \
# feature:            f4 -- f5 -- f6
REPO = os.path.join(TMP, "repo")
os.makedirs(REPO)
git(REPO, "init", "-q", "-b", "main")
git(REPO, "config", "user.email", "t@t")
git(REPO, "config", "user.name", "T")
git(REPO, "config", "commit.gpgsign", "false")
for i in (1, 2, 3):
    with open(os.path.join(REPO, "f%d" % i), "w") as fh:
        fh.write("%d\n" % i)
    git(REPO, "add", "f%d" % i)
    git(REPO, "commit", "-qm", "base commit %d" % i)
git(REPO, "checkout", "-qb", "feature")
for i in (4, 5, 6):
    with open(os.path.join(REPO, "f%d" % i), "w") as fh:
        fh.write("%d\n" % i)
    git(REPO, "add", "f%d" % i)
    git(REPO, "commit", "-qm", "feature commit %d" % i)

MAIN = subprocess.run(["git", "-C", REPO, "rev-parse", "main"],
                      check=True, stdout=subprocess.PIPE,
                      text=True).stdout.strip()
HEAD = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                      check=True, stdout=subprocess.PIPE,
                      text=True).stdout.strip()

# --- parse_range --------------------------------------------------------------
base_rev, head_rev, base_sha, head_sha = m.parse_range(REPO, "main..HEAD")
check("two-dot resolves", (base_rev, head_rev, base_sha, head_sha) ==
      ("main", "HEAD", MAIN, HEAD))

base_rev, head_rev, base_sha, head_sha = m.parse_range(REPO, "main")
check("bare branch means base..HEAD", (base_rev, head_rev) == ("main", "HEAD"))
check("bare branch resolves base", base_sha == MAIN and head_sha == HEAD)

base_rev, head_rev, base_sha, head_sha = m.parse_range(REPO, "main...HEAD")
check("three-dot uses merge base", base_sha == MAIN)

try:
    m.parse_range(REPO, "no-such-branch..HEAD")
    check("unresolvable range dies", False)
except SystemExit:
    check("unresolvable range dies", True)

# --- commits_between ----------------------------------------------------------
commits = m.commits_between(REPO, MAIN, HEAD)
check("three commits in range", len(commits) == 3)
check("oldest first", commits[0]["subject"] == "feature commit 4"
      and commits[2]["subject"] == "feature commit 6")
check("shas are full", all(len(c["sha"]) == 40 for c in commits))

git(REPO, "checkout", "-qb", "mergy", "main")
subprocess.run(["git", "-C", REPO, "merge", "-q", "--no-ff", "-m",
                "merge feature", "feature"], check=True,
               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
with_merges = m.commits_between(REPO, MAIN, "mergy")
without_merges = m.commits_between(REPO, MAIN, "mergy", no_merges=True)
check("merge commits included by default",
      any(c["subject"] == "merge feature" for c in with_merges))
check("--no-merges excludes them",
      all(c["subject"] != "merge feature" for c in without_merges)
      and len(without_merges) == len(with_merges) - 1)
git(REPO, "checkout", "-q", "feature")
git(REPO, "branch", "-qD", "mergy")

# --- detect_base --------------------------------------------------------------
detected = m.detect_base(REPO)
check("detect_base finds main", detected and detected[0] == "main", detected)

m.remember_base(REPO, "upstream/main")
cfg = m.load_config()
check("remember_base persisted",
      cfg["repos"][REPO]["last_base"] == "upstream/main")
git(REPO, "branch", "upstream/main", "main")
detected = m.detect_base(REPO)
check("last used base wins", detected == ("upstream/main", "last used"),
      detected)

# --- sessions -----------------------------------------------------------------
sess = m.new_session(REPO, "main", "HEAD", MAIN, HEAD, commits,
                     head_ref="feature")
path = m.session_path(REPO, MAIN, HEAD)
m.save_session(sess, path)
check("session file created", os.path.exists(path))

loaded = m.load_session(path)
check("round trip", loaded["base"] == MAIN and loaded["head"] == HEAD
      and len(loaded["commits"]) == 3)
check("progress starts at 0", m.progress(loaded) == (0, 3))

m.set_reviewed(loaded, commits[0]["sha"], True)
m.set_note(loaded, commits[0]["sha"], "first pass")
m.set_reviewed(loaded, commits[1]["sha"], True)
m.save_session(loaded, path)
loaded = m.load_session(path)
check("marks survive reload", m.progress(loaded) == (2, 3))
check("note survives reload",
      loaded["state"][commits[0]["sha"]]["note"] == "first pass")

latest = m.latest_session(REPO)
check("latest_session finds it", latest and latest["base"] == MAIN)

found = m.find_sessions(REPO)
check("find_sessions filters by repo", len(found) == 1)
check("find_sessions(all) finds it too", len(m.find_sessions()) >= 1)

# --- toggle / note plumbing ---------------------------------------------------
m.cmd__toggle(path, commits[2]["sha"])
sess = m.load_session(path)
check("_toggle marks reviewed",
      sess["state"][commits[2]["sha"]]["reviewed"] is True)
m.cmd__toggle(path, commits[2]["sha"])
sess = m.load_session(path)
check("_toggle unmarks",
      sess["state"][commits[2]["sha"]]["reviewed"] is False)

# --- resolve_commit -----------------------------------------------------------
sess = m.load_session(path)
check("resolve by index", m.resolve_commit(sess, "1") == commits[0]["sha"])
check("resolve by short sha",
      m.resolve_commit(sess, commits[1]["sha"][:8]) == commits[1]["sha"])
check("resolve unknown -> None", m.resolve_commit(sess, "zzzzzzzz") is None)

# --- rendering ----------------------------------------------------------------
m.set_reviewed(sess, commits[0]["sha"], True)
m.set_note(sess, commits[1]["sha"], "check the off-by-one\nsecond line")
listing = m.render_list(sess)
lines = listing.splitlines()
check("status line first", "2/3 reviewed" in lines[0], lines[0])
check("help line second", "space toggle" in lines[1] and "^f zoom" in lines[1],
      lines[1])
c1 = next(l for l in lines if l.startswith(commits[0]["sha"]))
c2 = next(l for l in lines if l.startswith(commits[1]["sha"]))
c3 = next(l for l in lines if l.startswith(commits[2]["sha"]))
check("reviewed glyph", "✔" in c1)
check("pending glyph", "○" in c3)
check("note marker + first line only",
      "✎ check the off-by-one" in c2 and "second line" not in c2)

preview = m.render_preview(sess, commits[1]["sha"])
check("preview has note banner", "✎ your note:" in preview
      and "second line" in preview)
check("preview has diff", "feature commit 5" in preview
      and "diff --git" in preview)

# --- export -------------------------------------------------------------------
md = m.export_markdown(sess)
check("markdown header",
      "## Commit review: main..HEAD (2/3 reviewed)" in md, md.splitlines()[0])
check("markdown checked item",
      "- [x] `%s` feature commit 4" % commits[0]["sha"][:7] in md)
check("markdown multi-line note as blockquote",
      "> check the off-by-one" in md and "> second line" in md)

txt = m.export_text(sess)
check("text format", "[x] %s feature commit 4" % commits[0]["sha"][:7] in txt
      and "note: check the off-by-one" in txt)

payload = json.loads(m.export_json(sess))
check("json format", payload["reviewed"] == 2 and payload["total"] == 3
      and payload["commits"][1]["note"].startswith("check the off-by-one"))

# --- is_stale -----------------------------------------------------------------
m.save_session(sess, path)  # persist rendering-section mutations for adoption
check("fresh session not stale", m.is_stale(sess) is False)
with open(os.path.join(REPO, "f7"), "w") as fh:
    fh.write("7\n")
git(REPO, "add", "f7")
git(REPO, "commit", "-qm", "feature commit 7")
check("branch moved -> stale", m.is_stale(sess) is True)

# --- adopt_forward_session ----------------------------------------------------
NEW_HEAD = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                          check=True, stdout=subprocess.PIPE,
                          text=True).stdout.strip()
new_commits = m.commits_between(REPO, MAIN, NEW_HEAD)
adopted, new_path, old = m.adopt_forward_session(REPO, MAIN, NEW_HEAD,
                                                 new_commits)
check("adoption happens on fast-forward", adopted is not None)
check("marks carried forward", m.progress(adopted)[0] == 2)
check("note carried forward",
      adopted["state"][commits[1]["sha"]]["note"]
      .startswith("check the off-by-one"))
check("old session file removed", not os.path.exists(path))
check("new session has 4 commits", len(adopted["commits"]) == 4)

# a diverged head (rebase) must NOT adopt
git(REPO, "checkout", "-qb", "diverged", "main")
with open(os.path.join(REPO, "div"), "w") as fh:
    fh.write("div\n")
git(REPO, "add", "div")
git(REPO, "commit", "-qm", "diverged commit")
DIV_HEAD = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                          check=True, stdout=subprocess.PIPE,
                          text=True).stdout.strip()
div_commits = m.commits_between(REPO, MAIN, DIV_HEAD)
adopted2, _, _ = m.adopt_forward_session(REPO, MAIN, DIV_HEAD, div_commits)
check("diverged head does not adopt", adopted2 is None)
git(REPO, "checkout", "-q", "feature")

# --- config -------------------------------------------------------------------
check("config file written under XDG_CONFIG_HOME",
      os.path.exists(m.CONFIG_FILE))


# ==============================================================================
# pre-review checks
# ==============================================================================

# --- packaging fixture repo ---------------------------------------------------
# main:    debian skeleton, mypkg 1.0-1 (Debian), tagged logical/1.0-1
# feature: new ubuntu1 stanza w/ LP ref, maintainer updated, good.patch (ok),
#          bad.patch (no DEP-3, not in series)
PKG = os.path.join(TMP, "pkg-repo")
os.makedirs(os.path.join(PKG, "debian", "patches"))
os.makedirs(os.path.join(PKG, "debian", "source"))
git(PKG, "init", "-q", "-b", "main")
git(PKG, "config", "user.email", "t@t")
git(PKG, "config", "user.name", "T")
git(PKG, "config", "commit.gpgsign", "false")


def wfile(repo, path, content):
    with open(os.path.join(repo, path), "w") as fh:
        fh.write(content)


wfile(PKG, "debian/changelog", """mypkg (1.0-1) unstable; urgency=low

  * Initial release.

 -- Debian Dev <ddev@debian.org>  Mon, 01 Jan 2024 00:00:00 +0000
""")
wfile(PKG, "debian/control", """Source: mypkg
Maintainer: Debian Dev <ddev@debian.org>
Build-Depends: debhelper
""")
wfile(PKG, "debian/source/format", "3.0 (quilt)\n")
wfile(PKG, "debian/patches/existing.patch", """Subject: existing patch
Forwarded: https://example.com/1
Last-Update: 2024-01-01

--- a/x
+++ b/x
""")
wfile(PKG, "debian/patches/series", "existing.patch\n")
wfile(PKG, "x", "hello\n")
git(PKG, "add", "-A")
git(PKG, "commit", "-qm", "base 1.0-1")
git(PKG, "tag", "logical/1.0-1")

git(PKG, "checkout", "-qb", "mp-branch")
wfile(PKG, "debian/changelog", """mypkg (1.0-1ubuntu1) questing; urgency=medium

  * Fix the thing. (LP: #1234567)

 -- Ubuntu Dev <udev@ubuntu.com>  Thu, 09 Oct 2026 10:00:00 +0200

mypkg (1.0-1) unstable; urgency=low

  * Initial release.

 -- Debian Dev <ddev@debian.org>  Mon, 01 Jan 2024 00:00:00 +0000
""")
wfile(PKG, "debian/control", """Source: mypkg
Maintainer: Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>
XSBC-Original-Maintainer: Debian Dev <ddev@debian.org>
Build-Depends: debhelper
""")
wfile(PKG, "debian/patches/good.patch", """Subject: good patch
Forwarded: https://example.com/merge/123
Last-Update: 2026-10-09

--- a/x
+++ b/x
""")
wfile(PKG, "debian/patches/series", "existing.patch\ngood.patch\n")
git(PKG, "add", "-A")
git(PKG, "commit", "-qm", "fix the thing (LP: #1234567)")
wfile(PKG, "debian/patches/bad.patch", "--- a/y\n+++ b/y\n@@ -0,0 +1 @@\n+bad\n")
git(PKG, "add", "debian/patches/bad.patch")
git(PKG, "commit", "-qm", "add questionable patch")


def rev_parse(repo, rev):
    return subprocess.run(["git", "-C", repo, "rev-parse", rev], check=True,
                          stdout=subprocess.PIPE, text=True).stdout.strip()


PMAIN = rev_parse(PKG, "main")
PHEAD = rev_parse(PKG, "HEAD")
pcommits = m.commits_between(PKG, PMAIN, PHEAD)
psess = m.new_session(PKG, "main", "HEAD", PMAIN, PHEAD, pcommits,
                      head_ref="mp-branch")
payload = m.run_checks(psess)
psess["checks"] = payload


def by_id(results, cid):
    return [r for r in results if r["id"] == cid]


def symbols(results, cid):
    return sorted(r["symbol"] for r in by_id(results, cid))


res = payload["results"]
check("changelog-stanza +", symbols(res, "changelog-stanza") == ["+"])
check("changelog-format +", symbols(res, "changelog-format") == ["+"])
check("changelog-version +", symbols(res, "changelog-version") == ["+"])
check("changelog-codename +", symbols(res, "changelog-codename") == ["+"])
check("bugref finds LP number",
      "LP: #1234567" in by_id(res, "changelog-bugref")[0]["message"])
check("maintainer +", symbols(res, "maintainer") == ["+"])
check("patch-series flags unlisted patch",
      symbols(res, "patch-series") == ["?"]
      and "bad.patch" in by_id(res, "patch-series")[0]["message"])
check("patch-dep3 flags bad patch twice, ok patch passes",
      symbols(res, "patch-dep3") == ["!", "!", "+"])
check("logical-tag +", symbols(res, "logical-tag") == ["+"],
      by_id(res, "logical-tag"))

bad_commit = pcommits[1]["sha"]   # adds bad.patch
good_commit = pcommits[0]["sha"]  # adds good.patch
check("per-commit results pinned to the right commit",
      bad_commit in payload["commit"] and good_commit not in payload["commit"])
check("per-commit flags no-Forwarded as !",
      any(r["symbol"] == "!" for r in payload["commit"][bad_commit]))

# non-packaging repo: everything N, nothing actionable
plain = m.run_checks(m.new_session(REPO, "main", "HEAD", MAIN, HEAD,
                                   m.commits_between(REPO, MAIN, HEAD)))
check("non-packaging repo is all N/+",
      all(r["symbol"] in ("N", "+") for r in plain["results"]))
check("non-packaging reports N for packaging checks",
      symbols(plain["results"], "maintainer") == ["N"]
      and symbols(plain["results"], "changelog-stanza") == ["N"])

# --- negative variant branch --------------------------------------------------
git(PKG, "checkout", "-qb", "neg", "main")
wfile(PKG, "debian/changelog", """mypkg (1.0-1ubuntu1) UNRELEASED; urgency=medium

  * WIP

 -- Ubuntu Dev <udev@ubuntu.com>  Thu, 09 Oct 2026 10:00:00 +0200

mypkg (1.0-1) unstable; urgency=low

  * Initial release.

 -- Debian Dev <ddev@debian.org>  Mon, 01 Jan 2024 00:00:00 +0000
""")
wfile(PKG, "debian/patches/series", "existing.patch\nghost.patch\n")
git(PKG, "add", "-A")
git(PKG, "commit", "-qm", "sloppy wip")
NHEAD = rev_parse(PKG, "HEAD")
nsess = m.new_session(PKG, "main", "HEAD", PMAIN, NHEAD,
                      m.commits_between(PKG, PMAIN, NHEAD), head_ref="neg")
nres = m.run_checks(nsess)["results"]
check("UNRELEASED codename -> ?",
      symbols(nres, "changelog-codename") == ["?"])
check("missing LP ref -> ?",
      symbols(nres, "changelog-bugref") == ["?"])
check("maintainer not updated -> !",
      symbols(nres, "maintainer") == ["!"])
check("series lists missing patch -> !",
      symbols(nres, "patch-series") == ["!"]
      and "ghost.patch" in by_id(nres, "patch-series")[0]["message"])
git(PKG, "checkout", "-q", "mp-branch")

# --- rendering & export with checks -------------------------------------------
listing = m.render_list(psess)
bad_line = next(l for l in listing.splitlines() if l.startswith(bad_commit))
good_line = next(l for l in listing.splitlines() if l.startswith(good_commit))
check("bad commit gets ⚠ badge", "⚠" in bad_line)
check("good commit has no badge", "⚠" not in good_line)
check("status line shows checks", "checks" in listing.splitlines()[0])

preview = m.render_preview(psess, bad_commit)
check("preview shows per-commit check", "no Forwarded: header" in preview)

report = m.render_report(psess)
check("report lists checks", "patch-dep3" in report
      and "per-commit:" in report and "pre-review checks" in report)

md = m.export_markdown(psess)
check("export has checks section", "### Pre-review checks" in md
      and "patch not in series: bad.patch" in md)
js = json.loads(m.export_json(psess))
check("json export embeds checks", js["checks"]["results"]
      and js["checks"]["commit"][bad_commit])

# --- cmd_check exit codes ------------------------------------------------------
import types

m.save_session(nsess, m.session_path(PKG, PMAIN, NHEAD))
cwd = os.getcwd()
os.chdir(PKG)
try:
    try:
        m.cmd_check(types.SimpleNamespace(range="main..neg", refresh=True))
        check("cmd_check exits 1 on failures", False)
    except SystemExit as exc:
        check("cmd_check exits 1 on failures", exc.code == 1)
finally:
    os.chdir(cwd)

m.save_session(m.new_session(REPO, "main", "HEAD", MAIN, HEAD,
                             m.commits_between(REPO, MAIN, HEAD),
                             head_ref="feature"),
               m.session_path(REPO, MAIN, HEAD))
os.chdir(REPO)
try:
    try:
        m.cmd_check(types.SimpleNamespace(range="main..HEAD", refresh=True))
        check("cmd_check exits 0 when clean", True)
    except SystemExit as exc:
        check("cmd_check exits 0 when clean", False, exc.code)
finally:
    os.chdir(cwd)

# --- user hooks ----------------------------------------------------------------
check("hook line: tab form",
      m.parse_hook_line("+\tall good", "h") ==
      {"id": "hook:h", "symbol": "+", "message": "all good"})
check("hook line: space form",
      m.parse_hook_line("! broken", "h")["symbol"] == "!")
check("hook line: garbage -> ?",
      m.parse_hook_line("garbage line", "h")["symbol"] == "?")

for scope in ("range", "commit"):
    os.makedirs(os.path.join(m.HOOKS_DIR, scope))
wfile(m.HOOKS_DIR, "range/00-info",
      "#!/bin/sh\nprintf '+\\trange hook ran on %s\\n' \"$COMMIT_REVIEW_RANGE\"\n")
wfile(m.HOOKS_DIR, "range/99-broken",
      "#!/bin/sh\necho 'broken hook' >&2\nexit 3\n")
wfile(m.HOOKS_DIR, "commit/10-peek",
      "#!/bin/sh\nprintf '?\\tsaw: %s\\n' \"$COMMIT_REVIEW_SUBJECT\"\n")
os.chmod(os.path.join(m.HOOKS_DIR, "range/00-info"), 0o755)
os.chmod(os.path.join(m.HOOKS_DIR, "range/99-broken"), 0o755)
os.chmod(os.path.join(m.HOOKS_DIR, "commit/10-peek"), 0o755)

hpayload = m.run_checks(psess)
check("range hook result collected",
      any(r["id"] == "hook:00-info" and r["symbol"] == "+"
          and "main..HEAD" in r["message"] for r in hpayload["results"]))
check("broken hook -> ? with exit code",
      any(r["id"] == "hook:99-broken" and r["symbol"] == "?"
          and "exited 3" in r["message"] for r in hpayload["results"]))
check("commit hook runs per commit",
      any(r["id"] == "hook:10-peek" and r["symbol"] == "?"
          for r in hpayload["commit"].get(good_commit, [])))
check("hook env carries subject",
      any("fix the thing" in r["message"]
          for r in hpayload["commit"].get(good_commit, [])
          if r["id"] == "hook:10-peek"))

# --- pager / diff formatting ----------------------------------------------------
os.environ.pop("GIT_PAGER", None)
check("no core.pager -> raw preview", m.diff_formatter(REPO) is None)
git(REPO, "config", "core.pager", "delta")
check("core.pager=delta -> delta formatter",
      m.diff_formatter(REPO) == "delta --paging=never"
      or not m.shutil.which("delta"))
git(REPO, "config", "core.pager", "less -R")
check("core.pager=less -> raw preview", m.diff_formatter(REPO) is None)
git(REPO, "config", "--unset", "core.pager")
os.environ["GIT_PAGER"] = "delta"
check("GIT_PAGER respected",
      m.diff_formatter(REPO) == "delta --paging=never"
      or not m.shutil.which("delta"))
os.environ.pop("GIT_PAGER")

print("\n%d failures" % len(failures) if failures else "\nALL PASS")
sys.exit(1 if failures else 0)
