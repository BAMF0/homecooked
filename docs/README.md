# ppa-autopkgtest

Trigger and watch [autopkgtests](https://autopkgtest.ubuntu.com) for a Launchpad PPA — interactive checklist, parallel submission, live status dashboard, and exportable results for merge proposal comments.

Single Python 3 file, stdlib only (no pip dependencies). Uses `fzf` for interactive selection when available.

## Installation

```bash
make install    # symlinks tools/* into ~/.local/bin/
make uninstall  # removes the symlinks
```

Or manually:

```bash
ln -s "$PWD/tools/ppa-autopkgtest" ~/.local/bin/ppa-autopkgtest
```

## Authentication

The autopkgtest server requires Launchpad SSO — anonymous requests get HTTP 403. Set up credentials once:

```bash
ppa-autopkgtest auth login
```

The interactive wizard offers three paths:

1. **Firefox auto-import** — reads the `session` cookie directly from your Firefox profile (deb/snap/flatpak). No copy-pasting needed.
2. **Paste from browser** — log into https://autopkgtest.ubuntu.com, open devtools (F12 → Network → reload → right-click any `request.cgi` request → "Copy as cURL"), paste it here. The parser accepts curl commands, `Cookie:` headers, or raw `session=…` pairs.
3. **API key** — enter a `user:key` issued by Ubuntu Release Management.

Non-interactive:

```bash
ppa-autopkgtest auth login --firefox        # auto-import from Firefox
ppa-autopkgtest auth login --cookie 'session=…'
ppa-autopkgtest auth login --api-key 'user:key'
echo 'session=…' | ppa-autopkgtest auth login --cookie -   # from stdin / password manager
```

Check status:

```bash
ppa-autopkgtest auth         # probe & show current identity
ppa-autopkgtest auth clear   # remove stored credentials
```

Credentials are stored in `~/.config/ppa-autopkgtest/auth` (mode 0600). Cookie values are masked in all display output.

## Triggering tests

### Interactive (default)

```bash
ppa-autopkgtest
ppa-autopkgtest --release stonking --ppa bamf0/my-ppa
```

Fetches the PPA's published sources from Launchpad, presents an fzf checklist (all pre-selected, SPACE to toggle, CTRL-A for all, ENTER to accept), then an architecture picker. Confirms before submitting.

### Non-interactive

```bash
ppa-autopkgtest --packages casper,zfs-linux --arch amd64,arm64 --yes
ppa-autopkgtest --packages casper=26.10.0 --arch amd64 --yes   # explicit version
ppa-autopkgtest --dry-run                                       # print URLs only
```

### Parallel submission

Requests are submitted in parallel with a live pacman-style braille spinner:

```bash
ppa-autopkgtest --packages casper,tomb,zfs-linux --arch amd64,arm64 --yes -j 4
```

- `-j` / `--concurrency` — parallel workers (default 4, max 16)
- The spinner shows `[i/N] N in flight…` and each result prints with a `[i/N]` prefix
- On auth failure or rate limiting, remaining requests are cancelled

The tool saves your last release/ppa/arches as defaults; bare `ppa-autopkgtest` reuses them.

## Status dashboard

### One-shot

```bash
ppa-autopkgtest status
ppa-autopkgtest status --arch amd64,arm64 --packages casper,tomb
```

Renders a color matrix — packages as rows, architectures as columns:

```
  autopkgtest · stonking · ppa:bamf0/my-ppa

  PACKAGE    AMD64       ARM64
  casper     ✖ 6m37s     —
  zfs-linux  ● 5m30s     ◷ #3/41

  ✔ 1 pass  ✖ 1 fail  ● 1 running  ◷ 1 queued
  ▸ = last trigger batch
```

Cell states: ✔ pass · ✖ fail · ⚡ tmpfail · ⚠ error · ● running (elapsed) · ◷ queued (position) · … starting · — none.

### Live watch

```bash
ppa-autopkgtest status --watch 20     # refresh every 20 seconds
```

Full-screen alternate-buffer dashboard with auto-refresh. Ctrl-C to exit.

Exit code: 1 if any completed cell is a fail/error (useful for scripting).

## Retrying failed tests

Retry all failed autopkgtests in one command:

```bash
ppa-autopkgtest retry                    # retry all failed tests
ppa-autopkgtest retry --dry-run          # show what would be retried
ppa-autopkgtest retry --arch amd64       # only retry amd64 failures
ppa-autopkgtest retry --packages casper   # only retry specific packages
ppa-autopkgtest retry -j 8              # 8 parallel workers
ppa-autopkgtest retry --yes             # skip confirmation
```

Gathers current results, identifies failed tests (`fail`, `error`, `tmpfail`), looks up their versions from the PPA, and re-submits them with the same parallel spinner as `trigger`. Shows which tests will be retried with their verdicts before submitting. Packages no longer in the PPA are skipped with a warning.

## Exporting results

Paste-ready output for Launchpad merge proposals:

```bash
ppa-autopkgtest export                           # plain text for Launchpad (default)
ppa-autopkgtest export --format markdown         # GitHub-flavored Markdown
ppa-autopkgtest export --format json             # machine-readable
```

The default format is plain text because Launchpad does not render Markdown:
merge-proposal descriptions show tables, emphasis and reference-style links
as literal characters, and only bare URLs are auto-linked. The default output
therefore avoids all Markdown syntax and uses plain URLs in
blank-line-separated paragraphs, which Launchpad renders cleanly:

```
Autopkgtest results for ppa:bamf0/foo, release stonking

casper 26.10.0 amd64: FAIL (6m37s) — https://autopkgtest.ubuntu.com/results/…/casper/20260903_143723_2f152@/log.gz

casper 26.10.0 arm64: RUNNING (4m12s)

tomb 2.13+dfsg-1 amd64: PASS (2m27s) — https://autopkgtest.ubuntu.com/results/…/tomb/20260904_124415_c6189@/log.gz

tomb 2.13+dfsg-1 arm64: QUEUED (#3/41)

Summary: 1 pass, 1 fail, 1 running, 1 queued

Full results: https://autopkgtest.ubuntu.com/user/bamf0/ppa/foo
```

`--format markdown` emits a GitHub-flavored Markdown table (not for Launchpad
— it does not render there) with reference-style links to keep the table
clean, for GitHub and other forges that do render Markdown:

```markdown
## Autopkgtest results

**PPA:** `ppa:bamf0/stonking-sudo-universe-transition-depends-sudo`
**Release:** stonking

| Package | Version | amd64 |
|---------|---------|-------|
| casper | 26.10.0 | [FAIL (6m37s)][1] |
| tomb | 2.13+dfsg-1 | [PASS (2m27s)][2] |

**Summary:** 1 pass · 1 fail

[Full results](https://autopkgtest.ubuntu.com/user/bamf0/ppa/stonking-sudo-universe-transition-depends-sudo)


[1]: https://autopkgtest.ubuntu.com/results/…/casper/20260903_143723_2f152@/log.gz
[2]: https://autopkgtest.ubuntu.com/results/…/tomb/20260904_124415_c6189@/log.gz
```

Each completed run links directly to its `log.gz`. Run *directory* URLs (`…/20260903_143723_2f152@/`) are plain object-store prefixes that 404 with `NoSuchKey`, so the tool links straight to the log. Queued/running cells show plain text (nothing to link to yet).

## Inspecting logs

Fetch and inspect autopkgtest result logs without leaving the terminal:

```bash
ppa-autopkgtest logs casper                    # full log in $PAGER
ppa-autopkgtest logs casper --summary          # verdicts + section timeline
ppa-autopkgtest logs casper --tail 50          # last 50 lines
ppa-autopkgtest logs casper --grep "FAIL|Error"  # filtered lines
ppa-autopkgtest logs casper --list             # all runs with verdicts
ppa-autopkgtest logs casper --run 20260903 --summary  # specific run (substring match)
ppa-autopkgtest logs casper --arch arm64 --summary
ppa-autopkgtest logs casper --no-pager         # print to stdout
```

### `--summary` view

Shows the section timeline (test bed setup, apt-source, summary, ...) and the test verdict block from the end of the log — the quickest way to see why a test failed:

```
casper/amd64 — FAIL (10m00s)
  version: 26.10.0  run: 20260904_125816_5c596@

  Timeline:
    test bed setup
    test bed setup
    summary

  Results:
    boot                     FAIL  non-zero exit status 1

  full log: https://autopkgtest.ubuntu.com/results/…/casper/20260904_125816_5c596@/log.gz
```

### `--list` view

All runs for a package+arch with verdicts and durations — pick a specific run with `--run <ID>`.

### `--grep` / `--tail`

ANSI-stripped, direct to stdout. `--grep` takes a Python regex; `--tail N` shows the last N lines.

### Full log

When stdout is a TTY, the full log is piped through `$PAGER` (default: `less -R`, preserving ANSI). Use `--no-pager` to print directly.

## Shell completions

Blazing fast, cache-backed (pure shell, no network on the completion path):

```bash
echo 'source <(ppa-autopkgtest completion bash)' >> ~/.bashrc
echo 'source <(ppa-autopkgtest completion zsh)' >> ~/.zshrc
```

Context-aware: `--packages` completes package names from the PPA (based on `--ppa`/`--release` or saved config); `--release` and `--ppa` complete from history; `--arch` is comma-aware.

Refresh completion caches:

```bash
ppa-autopkgtest completion --refresh
```

## Reference

### request.cgi URL format

```
https://autopkgtest.ubuntu.com/request.cgi?release=R&arch=A&package=P&trigger=P/V&ppa=owner/name
```

- `trigger`, `ppa`, `env` are repeatable parameters
- Version strings must be URL-encoded (`+` → `%2B`)
- The server validates that the trigger version is published in the PPA

### Authentication

- `X-Api-Key: user:key` cookie — issued by Ubuntu Release Management
- SSO session cookie — exported from your browser (the `auth login` wizard automates this)
- The server answers unknown clients with an anti-crawler JS cookie challenge; the tool solves it automatically

### Verdict codes (from result.tar exitcode)

| Code | State | Glyph |
|------|-------|-------|
| 0, 2 | pass | ✔ |
| 4, 6, 12, 14 | fail | ✖ |
| 8 | neutral | ◦ |
| 16 | tmpfail | ⚡ |
| 20 | error | ⚠ |
| 99 | denylisted | ⊘ |

### Files

| Path | Purpose |
|------|---------|
| `~/.config/ppa-autopkgtest/config` | saved defaults (release, ppa, arches) |
| `~/.config/ppa-autopkgtest/auth` | credentials (mode 0600) |
| `~/.local/state/ppa-autopkgtest/history.jsonl` | trigger batch history |
| `~/.cache/ppa-autopkgtest/results/` | cached result.tar verdicts |
| `~/.cache/ppa-autopkgtest/completion/` | completion cache files |