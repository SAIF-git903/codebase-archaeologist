# 🏺 Codebase Archaeologist

**Every codebase tells a story. This tool digs it up.**

Point it at any GitHub repository and it reconstructs the *history* of the
code — not what it does today, but **why it got this way**: which decisions
were made, what incidents shaped the architecture, and which strange-looking
code exists for a reason. Output is a cited markdown narrative
(`HISTORY.md`) — the onboarding document every senior engineer wishes existed.

Built on the Claude API.

## Why

- `git blame` tells you *who* and *when* — never *why*
- Documentation is perpetually stale
- The real rationale lives in PR review threads nobody rereads and in the
  heads of engineers who left

An LLM reading years of PR discussions is the first practical way to
synthesize all of it.

## What it produces

- A narrative history of the repo, organized into **eras**, with every claim
  cited to a PR or commit
- A **"Chesterton's Fences"** section: code a newcomer should *not* change
  without reading the cited history first
- Honest epistemics: every episode is labeled **stated** (the record explains
  the motivation) or **inferred** (pattern-reading, hedged accordingly)
- Reconciliation against the repo's *current* state, so abandoned scaffolds
  and orphaned docs get flagged instead of hallucinated into relevance

## Quick start

```bash
pip install -r requirements.txt

export GITHUB_TOKEN=github_pat_...      # fine-grained, public read-only is enough
export ANTHROPIC_API_KEY=sk-ant-...

# free dry run: fetch + cluster, no LLM calls
python archaeologist.py pallets/flask --max-prs 150 --ingest-only --cache flask.json

# full run: writes HISTORY.md (typically well under $1)
python archaeologist.py pallets/flask --cache flask.json --out HISTORY.md
```

Windows PowerShell: use `$env:GITHUB_TOKEN = "..."` instead of `export`.

Repos with no pull requests (solo projects, direct commits to main) are
handled automatically via a commit-history fallback.

**👉 See real output: [the generated history of Flask](examples/flask.md)** — 200 PRs, 2017–2026, reconstructed automatically.

## How it works

1. **Ingest** — merged PRs, review discussions, and touched files via the
   GitHub API (or raw commits as fallback)
2. **Cluster** — PRs are grouped into *episodes*: bursts of work close in
   time touching overlapping modules; bot-driven maintenance noise is swept
   into a single bucket
3. **Synthesize** — hierarchical LLM passes: label each episode
   (what/why/evidence quality), then weave a cited narrative, reconciled
   against a snapshot of the repo as it exists today
4. **Emit** — `HISTORY.md` with an episode index appendix

## Honest limitations

- Quality tracks input quality: repos with empty commit messages and no PR
  descriptions yield thin, heavily-hedged histories (which is itself a
  diagnostic of your project's institutional memory)
- The clusterer is a transparent heuristic (time gap + file-path overlap),
  not magic
- Inferences are labeled as such, but you should spot-check citations before
  trusting a history for real decisions

## Roadmap

- Diff-grounding: fetch actual patches for pivotal commits so claims cite code
- Linked-issue ingestion (incident tickets contain the "why" gold)
- Revert detection (a merge followed by its revert is the best story beat)
- **Chesterton's Fence bot**: a GitHub App that warns on PRs deleting
  historically significant code

## License

MIT
