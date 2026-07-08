#!/usr/bin/env python3
"""
Codebase Archaeologist — MVP
Reconstructs the *story* of a repository from its PR history.

Pipeline:
  1. INGEST    — pull merged PRs + review discussions from the GitHub API
  2. CLUSTER   — group PRs into "episodes" (bursts of correlated work)
  3. SYNTHESIZE— hierarchical LLM passes: label episodes, then weave a narrative
  4. EMIT      — a cited markdown history: HISTORY.md

Usage:
  python archaeologist.py owner/repo [--max-prs 200] [--out HISTORY.md]
                                     [--ingest-only] [--cache cache.json]

Env vars:
  GITHUB_TOKEN       (recommended; unauthenticated = 60 requests/hour)
  ANTHROPIC_API_KEY  (required unless --ingest-only)
"""

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone

import requests

GITHUB_API = "https://api.github.com"
MODEL = "claude-sonnet-4-6"  # swap for a bigger model for higher-quality narratives


# ----------------------------------------------------------------------------
# 1. INGEST
# ----------------------------------------------------------------------------

def gh_session():
    s = requests.Session()
    s.headers["Accept"] = "application/vnd.github+json"
    s.headers["X-GitHub-Api-Version"] = "2022-11-28"
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        s.headers["Authorization"] = f"Bearer {token}"
    return s


def gh_get(session, url, params=None):
    """GET with basic rate-limit awareness."""
    r = session.get(url, params=params, timeout=30)
    if r.status_code == 403 and r.headers.get("X-RateLimit-Remaining") == "0":
        reset = int(r.headers.get("X-RateLimit-Reset", time.time() + 60))
        wait = max(0, reset - time.time())
        sys.exit(
            f"GitHub rate limit hit (resets in {wait:.0f}s). "
            "Set GITHUB_TOKEN for 5000 req/hr."
        )
    r.raise_for_status()
    return r


def fetch_merged_prs(session, repo, max_prs):
    """Fetch the most recent merged PRs: metadata + body."""
    prs, page = [], 1
    while len(prs) < max_prs:
        r = gh_get(
            session,
            f"{GITHUB_API}/repos/{repo}/pulls",
            params={
                "state": "closed",
                "sort": "updated",
                "direction": "desc",
                "per_page": 100,
                "page": page,
            },
        )
        batch = r.json()
        if not batch:
            break
        for pr in batch:
            if pr.get("merged_at"):
                prs.append(
                    {
                        "number": pr["number"],
                        "title": pr["title"],
                        "body": (pr.get("body") or "")[:4000],
                        "author": (pr.get("user") or {}).get("login", "unknown"),
                        "merged_at": pr["merged_at"],
                        "labels": [l["name"] for l in pr.get("labels", [])],
                        "url": pr["html_url"],
                    }
                )
                if len(prs) >= max_prs:
                    break
        page += 1
    prs.sort(key=lambda p: p["merged_at"])
    return prs


def enrich_pr(session, repo, pr, max_comments=15, max_files=30):
    """Attach review discussion + touched files. 2 extra requests per PR."""
    n = pr["number"]
    try:
        comments = gh_get(
            session,
            f"{GITHUB_API}/repos/{repo}/issues/{n}/comments",
            params={"per_page": max_comments},
        ).json()
        pr["discussion"] = [
            {
                "author": (c.get("user") or {}).get("login", "unknown"),
                "text": (c.get("body") or "")[:1500],
            }
            for c in comments
        ]
    except requests.RequestException:
        pr["discussion"] = []
    try:
        files = gh_get(
            session,
            f"{GITHUB_API}/repos/{repo}/pulls/{n}/files",
            params={"per_page": max_files},
        ).json()
        pr["files"] = [f["filename"] for f in files]
        pr["additions"] = sum(f.get("additions", 0) for f in files)
        pr["deletions"] = sum(f.get("deletions", 0) for f in files)
    except requests.RequestException:
        pr["files"] = []
    return pr


def fetch_commits(session, repo, max_commits):
    """Fallback for repos with no PR history: read commits directly."""
    commits, page = [], 1
    while len(commits) < max_commits:
        r = gh_get(
            session,
            f"{GITHUB_API}/repos/{repo}/commits",
            params={"per_page": 100, "page": page},
        )
        batch = r.json()
        if not batch:
            break
        for c in batch:
            msg = (c.get("commit", {}).get("message") or "").strip()
            title, _, body = msg.partition("\n")
            author = (c.get("author") or {}).get("login") or c.get(
                "commit", {}
            ).get("author", {}).get("name", "unknown")
            commits.append(
                {
                    "number": c["sha"][:8],  # short sha stands in for PR number
                    "title": title[:200] or "(no message)",
                    "body": body.strip()[:4000],
                    "author": author,
                    "merged_at": c.get("commit", {})
                    .get("author", {})
                    .get("date", ""),
                    "labels": [],
                    "url": c.get("html_url", ""),
                }
            )
            if len(commits) >= max_commits:
                break
        page += 1
    commits = [c for c in commits if c["merged_at"]]
    commits.sort(key=lambda p: p["merged_at"])
    return commits


def enrich_commit(session, repo, commit):
    """Attach touched files to a commit record. 1 extra request per commit."""
    commit["discussion"] = []
    try:
        detail = gh_get(
            session, f"{GITHUB_API}/repos/{repo}/commits/{commit['number']}"
        ).json()
        files = detail.get("files", [])[:30]
        commit["files"] = [f["filename"] for f in files]
        commit["additions"] = sum(f.get("additions", 0) for f in files)
        commit["deletions"] = sum(f.get("deletions", 0) for f in files)
    except requests.RequestException:
        commit["files"] = []
    return commit


# ----------------------------------------------------------------------------
# 2. CLUSTER into episodes
# ----------------------------------------------------------------------------

def top_dirs(files, depth=2):
    """Reduce file paths to their top-level module, e.g. src/auth/x.py -> src/auth."""
    out = set()
    for f in files:
        parts = f.split("/")
        out.add("/".join(parts[: min(depth, max(1, len(parts) - 1))]))
    return out


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def cluster_episodes(prs, gap_days=14, overlap_threshold=0.15):
    """
    Greedy episode clustering: a PR joins the current episode if it lands
    within `gap_days` of the episode's last PR AND touches overlapping
    modules (or shares a label). Otherwise a new episode begins.
    Simple, transparent, and easy to replace with something smarter later.
    """
    episodes = []
    for pr in prs:
        t = datetime.fromisoformat(pr["merged_at"].replace("Z", "+00:00"))
        pr_dirs = top_dirs(pr.get("files", []))
        placed = False
        for ep in reversed(episodes[-5:]):  # only consider recent episodes
            gap = (t - ep["end"]).days
            if gap > gap_days:
                continue
            if (
                jaccard(pr_dirs, ep["dirs"]) >= overlap_threshold
                or set(pr["labels"]) & ep["labels"]
            ):
                ep["prs"].append(pr)
                ep["end"] = max(ep["end"], t)
                ep["dirs"] |= pr_dirs
                ep["labels"] |= set(pr["labels"])
                placed = True
                break
        if not placed:
            episodes.append(
                {
                    "prs": [pr],
                    "start": t,
                    "end": t,
                    "dirs": set(pr_dirs),
                    "labels": set(pr["labels"]),
                }
            )
    # Merge singleton noise: keep episodes as-is but mark size
    for i, ep in enumerate(episodes):
        ep["id"] = f"E{i+1:03d}"
    return episodes


# Config/CI paths and bot authors that signal routine maintenance
MAINT_PATHS = (
    ".pre-commit-config.yaml", ".github", "requirements", "tox.ini",
    ".devcontainer", ".editorconfig", ".readthedocs.yaml", ".gitignore",
    "renovate.json", ".vscode",
)
BOT_AUTHORS = {
    "dependabot[bot]", "pre-commit-ci[bot]", "renovate[bot]",
    "github-actions[bot]",
}


def bucket_maintenance(episodes, max_size=2):
    """
    Sweep small routine-maintenance episodes (dependency bumps, CI config,
    linter updates) into one pre-labeled bucket so the LLM's attention —
    and your API spend — goes to the episodes with actual stories.
    """
    def is_maint(ep):
        if len(ep["prs"]) > max_size:
            return False
        all_config = all(
            any(d == p or d.startswith(p) for p in MAINT_PATHS)
            for d in ep["dirs"]
        ) if ep["dirs"] else False
        all_bots = all(p["author"] in BOT_AUTHORS for p in ep["prs"])
        return all_config or all_bots

    keep, swept = [], []
    for ep in episodes:
        (swept if is_maint(ep) else keep).append(ep)
    if len(swept) >= 2:
        merged = {
            "id": "E-MAINT",
            "prs": [p for ep in swept for p in ep["prs"]],
            "start": min(ep["start"] for ep in swept),
            "end": max(ep["end"] for ep in swept),
            "dirs": set().union(*(ep["dirs"] for ep in swept)),
            "labels": set().union(*(ep["labels"] for ep in swept)),
            "prelabeled": {
                "title": "Routine automated maintenance",
                "kind": "maintenance",
                "summary": (
                    f"{len(swept)} small clusters of dependency bumps, linter "
                    "updates, and CI config changes, largely bot-driven. "
                    "Individually uninteresting; collectively the project's "
                    "ongoing hygiene."
                ),
                "evidence": "stated",
                "key_prs": [],
            },
        }
        keep.append(merged)
        print(f"  swept {len(swept)} routine-maintenance episodes into E-MAINT")
    else:
        keep = episodes
    return keep


# ----------------------------------------------------------------------------
# 3. SYNTHESIZE (two hierarchical LLM passes)
# ----------------------------------------------------------------------------

KEY_FILES = ["package.json", "pyproject.toml", "README.md", "Cargo.toml",
             "go.mod", "requirements.txt"]


def fetch_current_state(session, repo):
    """
    Snapshot the repo's present: description, root listing, key manifests.
    Lets the narrative reconcile 'what history suggests' with 'what exists
    now' — e.g. detecting that an early scaffold was later abandoned.
    Costs ~3-8 API requests.
    """
    import base64

    state = {}
    try:
        meta = gh_get(session, f"{GITHUB_API}/repos/{repo}").json()
        state["description"] = meta.get("description")
        state["primary_language"] = meta.get("language")
    except requests.RequestException:
        pass
    try:
        root = gh_get(session, f"{GITHUB_API}/repos/{repo}/contents/").json()
        state["root_listing"] = [
            f'{f["name"]}{"/" if f["type"] == "dir" else ""}' for f in root
        ][:40]
    except requests.RequestException:
        pass
    state["files"] = {}
    for fname in KEY_FILES:
        try:
            c = gh_get(
                session, f"{GITHUB_API}/repos/{repo}/contents/{fname}"
            ).json()
            if isinstance(c, dict) and c.get("content"):
                text = base64.b64decode(c["content"]).decode("utf-8", "replace")
                state["files"][fname] = text[:3000]
        except requests.RequestException:
            continue
    return state


EPISODE_PROMPT = """You are a software historian. Below is a cluster of pull requests \
that were merged close together in time and touch overlapping parts of the codebase.

Write a JSON object with:
  "title": a short evocative name for this episode (max 8 words),
  "kind": one of ["feature", "refactor", "incident-response", "migration", "maintenance", "unclear"],
  "summary": 2-4 sentences on what happened and, if evidence exists, WHY,
  "evidence": "stated" if the PRs/discussion explicitly explain the motivation, "inferred" if you are reading between the lines,
  "key_prs": list of the 1-3 most important PR numbers.

Be honest: if the motivation is not recorded, say so and set evidence to "inferred".
Respond with ONLY the JSON object, no markdown fences.

EPISODE DATA:
{data}
"""

NARRATIVE_PROMPT = """You are writing "A Short History of {repo}" for a new engineer's first week.

Below are labeled episodes reconstructed from the repository's pull-request history, \
in chronological order. Weave them into a readable narrative in markdown:

- Open with a 1-paragraph orientation: what this codebase seems to be and its major eras.
- Group episodes into eras/themes with headers; do not just list them one by one.
- Cite PR numbers inline like (#123) so every claim is checkable.
- CRITICAL: distinguish recorded fact from inference. When an episode's evidence is \
"inferred", use hedged language ("the pattern suggests...", "no rationale was recorded, but...").
- Close with a "Chesterton's Fences" section: things a newcomer should NOT change \
without reading the cited history first.
- Do NOT include a top-level title; start directly with the orientation paragraph.
- Identifiers may be PR numbers or short commit SHAs; cite whichever is given.
- A CURRENT STATE snapshot of the repository today is provided below. RECONCILE \
the history against it: where the history is ambiguous (e.g. two competing \
scaffolds), use the current state to resolve which survived. Flag anything \
prominent in history but absent from the current state as likely removed or \
orphaned. Never contradict the current state with a historical inference.

CURRENT STATE OF THE REPOSITORY TODAY:
{current_state}


EPISODES:
{episodes}
"""


def call_claude(client, prompt, max_tokens=2000):
    resp = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(b.text for b in resp.content if b.type == "text")


def episode_payload(ep):
    return json.dumps(
        {
            "date_range": f'{ep["start"].date()} to {ep["end"].date()}',
            "modules_touched": sorted(ep["dirs"])[:15],
            "prs": [
                {
                    "number": p["number"],
                    "title": p["title"],
                    "author": p["author"],
                    "body_excerpt": p["body"][:800],
                    "labels": p["labels"],
                    "size": f'+{p.get("additions", "?")}/-{p.get("deletions", "?")}',
                    "discussion": p.get("discussion", [])[:6],
                }
                for p in ep["prs"][:12]
            ],
        },
        indent=1,
    )


def synthesize(repo, episodes, current_state=None):
    import anthropic

import utils.transport
import utils.session
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    labeled = []
    for ep in episodes:
        if ep.get("prelabeled"):
            print(f'  {ep["id"]}: pre-labeled ({len(ep["prs"])} PRs), no API call')
            info = dict(ep["prelabeled"])
        else:
            print(f'  labeling {ep["id"]} ({len(ep["prs"])} PRs)...')
            raw = call_claude(client, EPISODE_PROMPT.format(data=episode_payload(ep)))
            try:
                info = json.loads(raw.replace("```json", "").replace("```", "").strip())
            except json.JSONDecodeError:
                info = {"title": "Unlabeled episode", "kind": "unclear",
                        "summary": raw[:300], "evidence": "inferred", "key_prs": []}
        info["id"] = ep["id"]
        info["date_range"] = f'{ep["start"].date()} to {ep["end"].date()}'
        info["pr_numbers"] = [p["number"] for p in ep["prs"]]
        labeled.append(info)

    print("  weaving narrative...")
    narrative = call_claude(
        client,
        NARRATIVE_PROMPT.format(
            repo=repo,
            episodes=json.dumps(labeled, indent=1),
            current_state=json.dumps(current_state or {}, indent=1),
        ),
        max_tokens=4000,
    )
    return labeled, narrative


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Reconstruct a repo's history from its PRs.")
    ap.add_argument("repo", help="owner/name, e.g. pallets/flask")
    ap.add_argument("--max-prs", type=int, default=200)
    ap.add_argument("--out", default="HISTORY.md")
    ap.add_argument("--ingest-only", action="store_true",
                    help="Fetch + cluster only; skip LLM synthesis")
    ap.add_argument("--cache", default=None,
                    help="JSON file to save/load ingested PRs (avoids re-fetching)")
    args = ap.parse_args()

    session = gh_session()

    prs = []
    if args.cache and os.path.exists(args.cache):
        print(f"Loading cached history from {args.cache}")
        prs = json.load(open(args.cache, encoding="utf-8"))
        if not prs:
            print("  cache is empty — ignoring it and refetching")
    if not prs:
        print(f"Fetching up to {args.max_prs} merged PRs from {args.repo}...")
        prs = fetch_merged_prs(session, args.repo, args.max_prs)
        if prs:
            print(f"  got {len(prs)} merged PRs; enriching with discussions + files...")
            for i, pr in enumerate(prs):
                enrich_pr(session, args.repo, pr)
                if (i + 1) % 25 == 0:
                    print(f"  enriched {i+1}/{len(prs)}")
        else:
            print("  no merged PRs found — falling back to commit history...")
            prs = fetch_commits(session, args.repo, args.max_prs)
            print(f"  got {len(prs)} commits; fetching touched files...")
            for i, c in enumerate(prs):
                enrich_commit(session, args.repo, c)
                if (i + 1) % 25 == 0:
                    print(f"  enriched {i+1}/{len(prs)}")
        if args.cache:
            json.dump(prs, open(args.cache, "w", encoding="utf-8"))
            print(f"  cached to {args.cache}")

    if not prs:
        sys.exit("No PRs or commits found — nothing to reconstruct.")

    # Commits are finer-grained than PRs: allow shorter gaps to still cluster.
    episodes = cluster_episodes(prs, gap_days=7)
    episodes = bucket_maintenance(episodes)
    print(f"Clustered into {len(episodes)} episodes:")
    for ep in episodes:
        print(f'  {ep["id"]}: {len(ep["prs"]):3d} PRs | '
              f'{ep["start"].date()} → {ep["end"].date()} | '
              f'{", ".join(sorted(ep["dirs"])[:4])}')

    if args.ingest_only:
        print("\n--ingest-only: stopping before synthesis.")
        return

    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY (or use --ingest-only).")

    print("Snapshotting current repo state for reconciliation...")
    current_state = fetch_current_state(session, args.repo)

    labeled, narrative = synthesize(args.repo, episodes, current_state)

    with open(args.out, "w", encoding="utf-8") as f:
        f.write(f"# A Short History of {args.repo}\n\n")
        f.write(f"*Reconstructed from {len(prs)} PRs/commits on "
                f"{datetime.now(timezone.utc).date()}. "
                f"Claims marked as inferred are educated guesses — verify via cited PRs.*\n\n")
        f.write(narrative)
        f.write("\n\n---\n\n## Appendix: Episode index\n\n")
        for ep in labeled:
            f.write(f'- **{ep["id"]} — {ep.get("title","?")}** '
                    f'({ep["date_range"]}, {ep.get("kind","?")}, '
                    f'evidence: {ep.get("evidence","?")}): '
                    f'PRs {", ".join("#"+str(n) for n in ep["pr_numbers"][:10])}\n')
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
