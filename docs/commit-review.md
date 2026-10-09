# commit-review

Interactive per-commit review checklist for merge proposals. Review a commit range one commit at a time in an fzf checklist — diff in the preview pane, SPACE to cross a commit off, notes attached to any commit — then export the result as a paste-ready markdown checklist for the MP comment.

Single Python 3 file, stdlib only. Uses `fzf` for the interactive UI.

## Installation

```bash
make install    # symlinks tools/* into ~/.local/bin/
```

## Starting a review

```bash
commit-review main..HEAD        # review a range
commit-review main              # shorthand for main..HEAD
commit-review main...HEAD       # three-dot: $(merge-base main HEAD)..HEAD
commit-review --base main --head feature-x
commit-review --pick            # pick the base branch interactively
commit-review                   # resume latest session, else auto-detect base
commit-review --no-merges main  # exclude merge commits
```

A bare branch name is treated as the base (review "everything on my branch since main"). Three-dot ranges review what the MP would actually change (merge-base semantics).

With no arguments, the tool resumes your latest session in the repo. With no session, it auto-detects a base — last-used base (saved per repo), then `origin/HEAD`, then `main`/`master` — and prints what it chose:

```
base: origin/main (auto-detected) · reviewing origin/main..HEAD — 9 commits
```

`--pick` opens an fzf branch picker (local + remote, most recent first) whose preview shows exactly the commits that base would put under review.

`--new` forces a fresh session for the range, discarding existing marks.

## The checklist

```
 3/9 reviewed · main..HEAD · checks 7+ 1? 1!
 space toggle · ^n note · ^e edit · ^o page · ^r checks · ^f zoom · esc done
  ✔ a1b2c3d fix typo in foo
  ✔ e4f5g6h refactor bar                                  ✎ drops py2 path
> ○ i7j8k9l add baz feature
```

- **Preview pane** — the highlighted commit's diff, with your saved note and any failing per-commit checks as a banner on top. Rendered through `delta` when that's your configured git pager
- **SPACE / ENTER** — toggle reviewed
- **CTRL-N** — one-line note, prefilled with the existing note for editing; empty clears it
- **CTRL-E** — edit the note in `$EDITOR` (multi-line notes)
- **CTRL-O** — page the full diff; git pages it itself, so your `core.pager`/`GIT_PAGER` (delta, less, …) applies
- **CTRL-R** — page the pre-review checks report
- **CTRL-F** — zoom the preview: cycles bottom 55% → full-screen 95% → side-by-side 60%
- **CTRL-W** — toggle preview line wrap · **CTRL-U/D** — scroll preview · typing filters the list
- **ESC** — done; prints a summary and how to resume

State is saved after every keystroke — you can quit any time and resume with `commit-review`.

## Sessions

Stored in `~/.local/state/commit-review/`, keyed by repo and the resolved base/head SHAs. Re-running the same range resumes where you left off.

- If the branch **advanced** (new commits on top), re-running the range carries your existing marks and notes forward to the new head.
- If the branch was **rebased**, the old session is left untouched and a fresh one starts; `list` marks it `[stale: branch moved]`.

```bash
commit-review list              # sessions for this repo, with progress
commit-review list --all        # every repo
commit-review status            # print the checklist + notes (no fzf)
commit-review clear main..HEAD  # discard a session
commit-review clear --all       # discard all sessions for this repo
```

## Notes without fzf

Everything is scriptable (this is also the fallback when fzf is missing):

```bash
commit-review toggle 3                  # by checklist position
commit-review toggle a1b2c3d            # by sha
commit-review note 3 check the off-by-one
commit-review note 3                    # interactive prompt
export COMMIT_REVIEW_NO_FZF=1           # force non-interactive mode
```

## Exporting the review

Paste-ready markdown for the MP comment:

```bash
commit-review export                    # markdown (default)
commit-review export --format text
commit-review export --format json
```

```markdown
## Commit review: main..HEAD (7/9 reviewed)

- [x] `a1b2c3d` fix typo in foo
- [x] `e4f5g6h` refactor bar — drops py2 path, intentional
- [ ] `i7j8k9l` add baz feature
```

Multi-line notes render as blockquotes under their item.

## Pre-review checks

A deterministic subset of the [Ubuntu MP review essentials](https://ubuntu.com/project/docs/contributors/advanced/review-a-merge-proposal/), run automatically when a session starts (results are cached in the session) and rated with the guide's own symbols: `+` OK · `!` not OK · `?` question · `N` not applicable · `S` skipped.

```
pre-review: 8 pass · 2 fail · 1 question — ^r in the checklist for the full report
```

| Check | Verifies |
|-------|----------|
| `changelog-stanza` | new stanza in `debian/changelog` vs. base |
| `changelog-format` | stanza parses: version, distribution, urgency, author trailer |
| `changelog-version` | valid version, newer than base, `ubuntuN` suffix not dropped |
| `changelog-codename` | targeted codename is a known release (catches `UNRELEASED`) |
| `changelog-bugref` | new stanza references `LP: #NNNNNNN` |
| `maintainer` | `update-maintainer` was run on `debian/control` |
| `patch-series` | series ↔ files consistency, `debian/source/format` agreement |
| `patch-dep3` | new patches have DEP-3 Subject/Description + `Forwarded:`/`Origin:`/`Bug-*:` |
| `logical-tag` | git-ubuntu repos: a `logical/*` tag matches the base changelog version |

Commits that add a patch failing series/DEP-3 get a `⚠` badge in the list and the details in their preview banner. Anything needing `debian/` files reports `N` on non-packaging repos, so other projects see no noise.

```bash
commit-review check              # print the full report; exit 1 if any '!'
commit-review check --refresh    # re-run after fixing something
```

In the checklist, **CTRL-R** pages the report. The markdown/text/json exports include a *Pre-review checks* section listing non-pass items — ready to paste into the MP comment.

### User hooks

Drop executables in `~/.config/commit-review/hooks.d/range/` (run once per session) or `hooks.d/commit/` (run per commit). They run after the built-ins, in filename order, in the repo root:

```sh
#!/bin/sh
# ~/.config/commit-review/hooks.d/range/50-ci
printf '+\tCI pipeline green\n'
```

- Environment: `COMMIT_REVIEW_REPO`, `_BASE`, `_HEAD`, `_RANGE`; commit hooks also get `_SHA` and `_SUBJECT`
- Output: one verdict per line, `<symbol>\t<message>` (`symbol` ∈ `+ ! ? N S`); a space works instead of a tab
- Non-zero exit or a 5s timeout becomes a `?` with the reason

## Files

| Path | Purpose |
|------|---------|
| `~/.local/state/commit-review/*.json` | review sessions (marks + notes + cached checks) |
| `~/.config/commit-review/config` | per-repo last-used base branch |
| `~/.config/commit-review/hooks.d/{range,commit}/` | user hook scripts |
