#!/usr/bin/env python3
"""Conservative cleanup across Uhrendoktor repositories."""

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

OWNER = "Uhrendoktor"
REPOS = ["freecad-cloth"]
PAGE = 100
BRANCH_DAYS = 90
RUN_DAYS = 30
PRESERVED = {"docs/screenshots", "gh-pages"}

class ApiError(RuntimeError):
    pass

def api(method, path):
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ApiError("GH_TOKEN/GITHUB_TOKEN is unavailable")
    req = urllib.request.Request(
        "https://api.github.com/" + path.lstrip("/"),
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "User-Agent": "Uhrendoktor-repository-cleanup",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            data = response.read()
            return json.loads(data) if data else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:240]
        raise ApiError(f"{method} {path}: HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ApiError(f"{method} {path}: {exc}") from exc

def paginate(path, key=None, max_pages=None):
    results = []
    total = None
    page = 1
    while True:
        sep = "&" if "?" in path else "?"
        payload = api("GET", f"{path}{sep}per_page={PAGE}&page={page}")
        values = payload.get(key) if key else payload
        if key and page == 1:
            total = payload.get("total_count")
        if not isinstance(values, list):
            raise ApiError(f"{path}: invalid list response")
        results.extend(values)
        if len(values) < PAGE or (max_pages and page >= max_pages):
            break
        page += 1
    return results, total is None or len(results) >= total, total

def dt(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)

def inspect_repo(name, now, dry_run):
    repo = f"{OWNER}/{name}"
    meta = api("GET", f"repos/{repo}")
    default = meta.get("default_branch")
    if not isinstance(default, str) or not default:
        raise ApiError(f"{repo}: default branch unknown")
    branches, complete, _ = paginate(f"repos/{repo}/branches")
    if not complete:
        raise ApiError(f"{repo}: branch inventory incomplete")
    prs, complete, _ = paginate(f"repos/{repo}/pulls?state=open")
    if not complete:
        raise ApiError(f"{repo}: open PR inventory incomplete")
    runs, runs_complete, run_total = paginate(
        f"repos/{repo}/actions/runs", "workflow_runs", max_pages=10
    )

    open_pr_heads, open_bases, open_pr_shas = set(), set(), set()
    for pr in prs:
        h, b = pr.get("head") or {}, pr.get("base") or {}
        if isinstance(h.get("ref"), str):
            open_pr_heads.add(h["ref"])
        if isinstance(b.get("ref"), str):
            open_bases.add(b["ref"])
        if isinstance(h.get("sha"), str):
            open_pr_shas.add(h["sha"])
    # Active workflow runs are already protected by status; retain their SHAs but
    # do not treat their branch names as open PR branches when pruning old runs.
    active_heads, active_shas = set(), set()
    for run in runs:
        if run.get("status") != "completed":
            if isinstance(run.get("head_branch"), str):
                active_heads.add(run["head_branch"])
            if isinstance(run.get("head_sha"), str):
                active_shas.add(run["head_sha"])

    # Keep the latest run per workflow and every run tied to an open PR.
    run_candidates = []
    run_note = None
    if runs_complete:
        latest = {}
        for run in runs:
            wid, rid, created = run.get("workflow_id"), run.get("id"), run.get("created_at")
            if isinstance(wid, int) and isinstance(rid, int) and isinstance(created, str):
                stamp = dt(created)
                if wid not in latest or stamp > latest[wid][0]:
                    latest[wid] = (stamp, rid)
        cutoff = now - timedelta(days=RUN_DAYS)
        for run in runs:
            wid, rid, created = run.get("workflow_id"), run.get("id"), run.get("created_at")
            if run.get("status") != "completed" or not isinstance(wid, int) or not isinstance(rid, int) or not isinstance(created, str):
                continue
            if dt(created) >= cutoff or latest.get(wid, (None, None))[1] == rid:
                continue
            if run.get("head_branch") in open_pr_heads or run.get("head_sha") in (open_pr_shas | active_shas):
                continue
            run_candidates.append({"id": rid, "workflow_id": wid, "created_at": created})
    else:
        # The repository-wide run endpoint is capped at 1,000 results.
        # A date-filtered zero-count query proves there are no runs old enough to delete.
        cutoff_day = (now - timedelta(days=RUN_DAYS)).date().isoformat()
        old_runs_path = (
            f"repos/{repo}/actions/runs?status=completed"
            f"&created=1970-01-01..{cutoff_day}"
        )
        old_runs, old_runs_complete, old_total = paginate(
            old_runs_path, "workflow_runs", max_pages=10
        )
        if old_total == 0:
            run_note = "verified no completed runs dated on or before the 30-day cutoff"
        else:
            run_note = (
                f"run history exceeds the complete inventory limit "
                f"(old completed run count={old_total}); no runs deleted"
            )

    branch_candidates = []
    cutoff = now - timedelta(days=BRANCH_DAYS)
    protected = open_pr_heads | open_bases | active_heads
    # Do not prune refs if the Actions inventory is incomplete; active run refs may be missing.
    for branch in (branches if runs_complete else []):
        name = branch.get("name")
        sha = (branch.get("commit") or {}).get("sha")
        if not isinstance(name, str) or not isinstance(sha, str):
            continue
        if name == default or name in protected or name in PRESERVED:
            continue
        if name.startswith(("simulation-evidence/", "release/")) or branch.get("protected") is not False:
            continue
        commit = api("GET", f"repos/{repo}/commits/{urllib.parse.quote(sha, safe='')}")
        date = ((commit.get("commit") or {}).get("committer") or {}).get("date")
        if not isinstance(date, str) or dt(date) >= cutoff:
            continue
        base = urllib.parse.quote(name, safe="")
        head = urllib.parse.quote(default, safe="")
        comparison = api("GET", f"repos/{repo}/compare/{base}...{head}")
        if comparison.get("behind_by") == 0:
            branch_candidates.append({"name": name, "sha": sha, "committed_at": date})

    deleted_branches, deleted_runs, failures = [], [], []
    if not dry_run:
        for branch in branch_candidates:
            ref = urllib.parse.quote(branch["name"], safe="/")
            try:
                api("DELETE", f"repos/{repo}/git/refs/heads/{ref}")
                deleted_branches.append(branch["name"])
            except ApiError as exc:
                failures.append(str(exc))
        if runs_complete:
            for run in run_candidates:
                try:
                    api("DELETE", f"repos/{repo}/actions/runs/{run['id']}")
                    deleted_runs.append(run["id"])
                except ApiError as exc:
                    failures.append(str(exc))

    return {
        "repository": repo,
        "default_branch": default,
        "branches_seen": len(branches),
        "open_prs": len(prs),
        "branch_candidates": branch_candidates,
        "workflow_runs_seen": len(runs),
        "workflow_run_inventory_complete": runs_complete,
        "workflow_run_total": run_total,
        "workflow_run_candidates": run_candidates if runs_complete else [],
        "run_cleanup_note": None if runs_complete else "incomplete Actions run inventory; no runs deleted",
        "deleted_branches": deleted_branches,
        "deleted_workflow_runs": deleted_runs,
        "failures": failures,
    }

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    report = {
        "generated_at": now.isoformat(),
        "dry_run": args.dry_run,
        "branch_retention_days": BRANCH_DAYS,
        "completed_run_retention_days": RUN_DAYS,
        "repositories": [],
        "errors": [],
    }
    for name in REPOS:
        try:
            item = inspect_repo(name, now, args.dry_run)
            report["repositories"].append(item)
            print(json.dumps({
                "repository": item["repository"],
                "branch_candidates": [b["name"] for b in item["branch_candidates"]],
                "workflow_run_candidates": len(item["workflow_run_candidates"]),
                "runs_inventory_complete": item["workflow_run_inventory_complete"],
                "deleted_branches": item["deleted_branches"],
                "deleted_runs": len(item["deleted_workflow_runs"]),
                "failures": item["failures"],
            }))
        except Exception as exc:
            report["errors"].append({"repository": f"{OWNER}/{name}", "error": str(exc)})
            print(json.dumps({"repository": f"{OWNER}/{name}", "error": str(exc)}))
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write("# Repository cleanup report\n\n")
            handle.write(json.dumps(report, indent=2))
            handle.write("\n")
    print(json.dumps(report, indent=2))
    if report["errors"] or any(x["failures"] for x in report["repositories"]):
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

# Global cleanup runner revision 1.
