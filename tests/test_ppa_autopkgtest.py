#!/usr/bin/env python3
"""Fixture tests for ppa-autopkgtest parsers and export, using real captured data."""
import importlib.util
from importlib.machinery import SourceFileLoader
import json
import os
import sys

TOOL_PATH = os.path.join(os.path.dirname(__file__), "..", "tools", "ppa-autopkgtest")
loader = SourceFileLoader("ppa_autopkgtest", os.path.abspath(TOOL_PATH))
spec = importlib.util.spec_from_loader(loader.name, loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)

failures = []


def check(name, cond, extra=""):
    print(("PASS" if cond else "FAIL") + "  " + name + ("  " + str(extra) if extra else ""))
    if not cond:
        failures.append(name)


# --- parse_index -------------------------------------------------------------
text = "stonking/amd64/c/casper/20260903_143723_2f152@/result.tar\n"
latest = m.parse_index(text, "stonking")
check("parse_index finds casper/amd64", ("amd64", "casper") in latest)
check("parse_index keeps latest run",
      latest.get(("amd64", "casper"), (None,))[0] == "20260903_143723_2f152@")

# --- parse_result_tar --------------------------------------------------------
import io, tarfile
def make_result_tar(exitcode, duration, version):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in [("exitcode", str(exitcode)), ("duration", str(duration)),
                           ("testpkg-version", "casper %s" % version)]:
            info = tarfile.TarInfo(name)
            info.size = len(data.encode())
            tar.addfile(info, io.BytesIO(data.encode()))
    return buf.getvalue()

data = make_result_tar(4, 397, "26.10.0")
code, secs, version = m.parse_result_tar(data)
check("parse_result_tar exitcode", code == 4, code)
check("parse_result_tar duration", secs == 397, secs)
check("parse_result_tar version", version == "26.10.0", version)
check("verdict mapping 4 -> fail", m.VERDICTS[code] == "fail")
check("human_secs", m.human_secs(397) == "6m37s")

# --- fetch_verdict: URLs point at log.gz, stale caches self-heal ------------
import tempfile
_tmp_cache = tempfile.mkdtemp()
m.RESULT_CACHE = _tmp_cache
run_path = "stonking/amd64/c/casper/20260903_143723_2f152@"
log_url = m.result_log_url("autopkgtest-stonking-bamf0-foo", run_path)
check("result_log_url ends in log.gz", log_url.endswith("/log.gz"), log_url)
check("result_log_url layout", log_url ==
      "https://autopkgtest.ubuntu.com/results/autopkgtest-stonking-bamf0-foo/"
      "stonking/amd64/c/casper/20260903_143723_2f152@/log.gz", log_url)
# seed a stale cache entry with an old-style run-directory URL
cache_file = m.result_cache_path("autopkgtest-stonking-bamf0-foo", run_path)
os.makedirs(os.path.dirname(cache_file), exist_ok=True)
with open(cache_file, "w") as f:
    json.dump({"state": "fail", "detail": "6m37s",
               "url": "https://autopkgtest.ubuntu.com/results/"
                      "autopkgtest-stonking-bamf0-foo/%s/" % run_path,
               "version": "26.10.0"}, f)
info = m.fetch_verdict("autopkgtest-stonking-bamf0-foo", run_path)
check("stale cache URL rewritten to log.gz", info["url"] == log_url,
      info["url"])
check("stale cache state preserved", info["state"] == "fail", info)

# --- parse_queues ------------------------------------------------------------
synthetic = json.dumps({
    "ppa": {"stonking": {"amd64": [
        "otherpkg\n{\"ppas\": [\"someone/else\"], \"triggers\": [\"otherpkg/1.0\"]}",
        "casper\n{\"ppas\": [\"bamf0/foo\"], \"triggers\": [\"casper/26.10.0\"]}",
        "zfs-linux\n{\"ppas\": [\"bamf0/foo\"], \"triggers\": [\"zfs-linux/2.4.4-1ubuntu1\"]}",
    ]}},
})
q = m.parse_queues(synthetic, "stonking", "bamf0/foo",
                   {"casper", "zfs-linux"}, {"amd64"})
check("parse_queues matches own ppa",
      q.get(("casper", "amd64")) == (2, 3), q)
check("parse_queues zfs position",
      q.get(("zfs-linux", "amd64")) == (3, 3), q)
q2 = m.parse_queues(synthetic, "stonking", "someone/else",
                    {"casper", "zfs-linux"}, {"amd64"})
check("parse_queues ignores other ppas", q2 == {}, q2)

# --- build_trigger_url -------------------------------------------------------
url = m.build_trigger_url("stonking", "amd64", "casper", "26.10.0",
                          "bamf0/my-ppa")
check("trigger url", url ==
      "https://autopkgtest.ubuntu.com/request.cgi?release=stonking&package=casper"
      "&arch=amd64&trigger=casper%2F26.10.0&ppa=bamf0%2Fmy-ppa", url)
url2 = m.build_trigger_url("stonking", "arm64", "tomb", "2.13+dfsg-1",
                           "bamf0/my-ppa")
check("trigger url encodes +", "tomb%2F2.13%2Bdfsg-1" in url2, url2)

# --- classify_response -------------------------------------------------------
cases = [
    (200, "<p>Test request submitted.</p>", "queued"),
    (403, "Test already queued:\nrelease", "already"),
    (403, "Test already running: foo", "already"),
    (403, '<form action="/login" method="post">Log in with Ubuntu SSO', "auth"),
    (403, "You are not allowed to upload casper", "forbidden"),
    (429, "too many tests", "rate-limited"),
    (404, "release foo not found", "not-found"),
    (400, "You have passed invalid args", "bad-request"),
    (0, "network error: boom", "error"),
]
for status, body, want in cases:
    got, detail = m.classify_response(status, body)
    check("classify %s -> %s" % (status, want), got == want,
          "%s (%s)" % (got, detail))

# --- auth: parse_cookie_input ------------------------------------------------
cookie_cases = [
    ("session=abc123", "session=abc123"),
    ("session=abc123; other=xyz", "session=abc123; other=xyz"),
    ("Cookie: session=abc123", "session=abc123"),
    ("curl 'https://autopkgtest.ubuntu.com/request.cgi' -H 'Cookie: session=abc123'",
     "session=abc123"),
    ('curl "https://x" --header "Cookie: session=abc; foo=bar"', "session=abc; foo=bar"),
]
for inp, want in cookie_cases:
    got = m.parse_cookie_input(inp)
    check("parse_cookie_input %r" % inp[:30], got == want,
          "%r want %r" % (got, want))
check("parse_cookie_input garbage", m.parse_cookie_input("not a cookie") is None)

# --- auth: inspect_cookie -----------------------------------------------------
import base64 as _b64
payload = _b64.urlsafe_b64encode(
    json.dumps({"nickname": "bamf0", "_permanent": True}).encode()).rstrip(b"=")
signed = payload.decode() + ".ts.sig"
info = m.inspect_cookie(signed)
check("inspect_cookie nickname", info.get("nickname") == "bamf0", info)
check("inspect_cookie garbage", m.inspect_cookie("not-a-cookie") == {})
check("inspect_cookie empty", m.inspect_cookie("") == {})

# --- auth: save_auth permissions --------------------------------------------
import tempfile, stat
tmp_auth = os.path.join(tempfile.mkdtemp(), "auth")
m.AUTH_FILE = tmp_auth
m.save_auth("cookie", "session=testvalue123")
mode = stat.S_IMODE(os.stat(tmp_auth).st_mode)
check("save_auth mode 0600", mode == 0o600, oct(mode))

# --- auth: mask --------------------------------------------------------------
check("mask short", m.mask("abc") == "abc…")
check("mask long", m.mask("abcdefghijklmnop").startswith("abcdefghij"))
check("mask empty", m.mask("") == "")

# --- export: Markdown with reference-style links -----------------------------
versions = {"casper": "26.10.0", "tomb": "2.13+dfsg-1"}
cells = {
    ("casper", "amd64"): m.Cell(state="fail", detail="6m37s",
                                url="https://x/casper/"),
    ("tomb", "amd64"): m.Cell(state="pass", detail="2m27s",
                              url="https://x/tomb/"),
}
md = m.export_markdown("stonking", "bamf0/foo", "bamf0", "foo",
                       ["casper", "tomb"], ["amd64"], versions, cells)
check("md has table header", "| Package | Version | amd64 |" in md)
check("md has ref link [1]", "[FAIL (6m37s)][1]" in md)
check("md has ref link [2]", "[PASS (2m27s)][2]" in md)
check("md has link def [1]", "[1]: https://x/caser/" in md or "[1]: https://x/casper/" in md)
check("md has link def [2]", "[2]: https://x/tomb/" in md)
check("md has summary", "**Summary:**" in md)
check("md has PPA", "ppa:bamf0/foo" in md)
check("md has results link", "[Full results]" in md)
check("md results link is ppa page",
      "https://autopkgtest.ubuntu.com/user/bamf0/ppa/foo" in md)

# --- export: Launchpad plain text (default format) --------------------------
cells2 = {
    ("casper", "amd64"): m.Cell(state="fail", detail="6m37s",
                                url="https://x/casper-log.gz"),
    ("casper", "arm64"): m.Cell(state="running", detail="4m12s"),
    ("tomb", "amd64"): m.Cell(state="pass", detail="2m27s",
                              url="https://x/tomb-log.gz"),
    ("tomb", "arm64"): m.Cell(state="queued", detail="#3/41"),
}
lp = m.export_launchpad("stonking", "bamf0/foo", "bamf0", "foo",
                        ["casper", "tomb"], ["amd64", "arm64"], versions,
                        cells2)
expected_lp = """\
Autopkgtest results for ppa:bamf0/foo, release stonking

casper 26.10.0 amd64: FAIL (6m37s) — https://x/casper-log.gz

casper 26.10.0 arm64: RUNNING (4m12s)

tomb 2.13+dfsg-1 amd64: PASS (2m27s) — https://x/tomb-log.gz

tomb 2.13+dfsg-1 arm64: QUEUED (#3/41)

Summary: 1 pass, 1 fail, 1 running, 1 queued

Full results: https://autopkgtest.ubuntu.com/user/bamf0/ppa/foo"""
check("lp exact output", lp == expected_lp, repr(lp))
check("lp lacks raw results index URL", "/results/autopkgtest-" not in lp)
for needle in ["ppa:bamf0/foo", "stonking", "casper 26.10.0",
               "tomb 2.13+dfsg-1", "FAIL (6m37s)", "PASS (2m27s)",
               "RUNNING (4m12s)", "QUEUED (#3/41)",
               "https://x/casper-log.gz", "https://x/tomb-log.gz",
               "Summary:", "1 pass", "1 fail", "1 running", "1 queued",
               "Full results:"]:
    check("lp contains %r" % needle, needle in lp)
for bad in ["##", "**", "`", "[1]", "[Full results](", "|---"]:
    check("lp lacks %r" % bad, bad not in lp)
paras = lp.split("\n\n")
check("lp running paragraph has no URL",
      all("http" not in p for p in paras if "RUNNING" in p))
check("lp queued paragraph has no URL",
      all("http" not in p for p in paras if "QUEUED" in p))

# --- export: JSON -----------------------------------------------------------
j = m.export_json("stonking", "bamf0/foo", "bamf0", "foo",
                  ["casper", "tomb"], ["amd64"], versions, cells)
parsed = json.loads(j)
check("json has ppa", parsed["ppa"] == "bamf0/foo")
check("json has casper fail", parsed["packages"][0]["archs"]["amd64"]["state"] == "fail")
check("json has url", parsed["packages"][0]["archs"]["amd64"]["url"] == "https://x/casper/")
check("json has summary", "fail" in parsed["summary"])
check("json results_url is ppa page",
      parsed["results_url"] == "https://autopkgtest.ubuntu.com/user/bamf0/ppa/foo",
      parsed.get("results_url"))

# --- logs: parse_log_sections + parse_log_summary ---------------------------
sample_log = """\
  0s autopkgtest [12:41:49]: starting date and time: 2026-09-04 12:41:49+0000
 56s autopkgtest [12:42:45]: @@@@@@@@@@@@@@@@@@@@ test bed setup
127s autopkgtest [12:50:22]: @@@@@@@@@@@@@@@@@@@@ apt-source casper
594s autopkgtest [12:58:09]: @@@@@@@@@@@@@@@@@@@@ summary
594s boot                 FAIL non-zero exit status 1
595s dkms-autopkgtest     PASS (superficial)
"""
sections = m.parse_log_sections(sample_log)
check("log sections", sections == ["test bed setup", "apt-source casper", "summary"], sections)
results = m.parse_log_summary(sample_log)
check("log summary 2 results", len(results) == 2, results)
check("log summary boot fail", results[0] == ("boot", "FAIL", "non-zero exit status 1"), results[0])
check("log summary dkms pass", results[1] == ("dkms-autopkgtest", "PASS", "(superficial)"), results[1])

# no summary block
no_summary = "  0s starting\n  1s test\n"
check("log no summary", m.parse_log_summary(no_summary) == [])

# --- logs: human_run_id -----------------------------------------------------
check("human_run_id", m.human_run_id("20260904_125816_5c596@") == "Sep 4 12:58",
      m.human_run_id("20260904_125816_5c596@"))

# --- logs: strip_ansi -------------------------------------------------------
check("strip_ansi", m.strip_ansi("\x1b[31mred\x1b[0m text") == "red text")

print()
if failures:
    print("FAILURES: %d" % len(failures))
    sys.exit(1)
print("ALL TESTS PASSED")
