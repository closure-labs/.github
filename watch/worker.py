"""Prepare in disposable checkouts. Revalidate only data in a separate clean job."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from common import (RECURRING, REGISTRY, WATCHES, WORKERS, SHA, api, digest, gate, key, now, outputs,
                    prhead, refs, require, snapshot)
from cutover import ready
from signals import status

WARN = "uptrail.status.json"
OUT = Path("out/candidates.json")


def target():
    repo = os.environ["GITHUB_REPOSITORY"].removeprefix("closure-labs/")
    require(repo in WORKERS and os.environ["GITHUB_REPOSITORY"] == "closure-labs/" + repo
            and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] in ("schedule", "workflow_dispatch"), "Untrusted caller")
    return repo


def check(info, repo):
    age = now() - datetime.fromisoformat(info["time"])
    require(info["schema"] == 1 and timedelta() <= age < timedelta(hours=36), "Stale snapshot")
    for branch in REGISTRY["branches"].get(repo, ["main"]):
        base = info["consumers"][repo + "@" + branch]["sha"]
        require(SHA.fullmatch(base), "Invalid base")
        if branch == "main":
            require(base == os.environ["GITHUB_SHA"], "Main moved after collection")
        for w in WATCHES.values():
            if w["repo"] != repo:
                continue
            item = info["records"][key(w, branch)]
            require(item["id"] == w["id"] and item["branch"] == branch and item["repo"] == repo
                    and item["policy"] == digest(w), "Worker policy mismatch")
            if item["eligible"]:
                require(w.get("edit") and item["status"] in ("OPEN", "CLOSED", "MERGED", "RELEASED",
                        "LOCKED", "UPDATE_AVAILABLE") and gate(w, item["evidence"])
                        and sorted(r["ref"] for r in item["evidence"]) == sorted(refs(w))
                        and all(r["status"] != "UNKNOWN" for r in item["evidence"]), "Invalid eligibility")


def git(directory, *args):
    return subprocess.check_output(["git", "-C", directory, *args], timeout=180).decode().rstrip("\n")


def diff(directory, allowed):
    paths = git(directory, "diff", "--no-renames", "--name-only", "-z", "HEAD").split("\0")
    require(not git(directory, "ls-files", "--others", "--exclude-standard"), "Unexpected untracked files")
    changes = {}
    for p in filter(None, paths):
        require(p in allowed, f"Disallowed edit {p}")
        path = directory / p
        require(not path.is_symlink() and path.resolve().is_relative_to(directory.resolve()), "Unsafe path")
        if path.exists():
            require(path.is_file() and path.stat().st_size <= 2_000_000, "Invalid candidate file")
            changes[p] = path.read_bytes().decode()
        else:
            changes[p] = None
    return changes


def run_recipe(directory, repo, ident, item, weekly):
    command = ["python3", ".github/upstream/prepare.py", ident]
    if repo == "maestro":
        command = ["nix", "run", "--accept-flake-config", ".#devenv", "--", "tasks", "run",
                   "--mode", "single", "--option", "packages:pkgs!", "", "ci:upstream"]
    if item.get("branch", "main") != "main":
        # Run main's reviewed adapter against release sources even before a backport.
        command[1] = str(Path("target/.github/upstream/prepare.py").resolve())
    env = {k: v for k, v in os.environ.items() if k not in (
        "GITHUB_OUTPUT", "GITHUB_ENV", "GITHUB_PATH", "GITHUB_STATE", "ACTIONS_RUNTIME_TOKEN")}
    env.update(WATCH_RECORD=json.dumps(item), WATCH_ID=ident, WATCH_WEEKLY=str(int(weekly)),
               PYTHONDONTWRITEBYTECODE="1")
    subprocess.run(command, cwd=directory, env=env, check=True, timeout=15000)


def attempt(repo, branch, base, ident, item, weekly):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "source"
        git("target", "worktree", "add", "--detach", str(work), base)
        try:
            run_recipe(work, repo, ident, item, weekly)
            require(git(work, "rev-parse", "HEAD") == base, "Recipe advanced HEAD")
            return diff(work, WATCHES[ident]["edit"] if ident != "observe" else [])
        finally:
            git("target", "worktree", "remove", "--force", str(work))


def prepare(repo, info):
    check(info, repo)
    weekly = now().weekday() == 0 or os.environ.get("FORCE") == "true"
    enabled = os.getenv("ENABLED") == "true" and os.getenv("DRY_RUN") != "true"
    publish = enabled and ready(repo)
    proposals, errors = [], []
    for branch in REGISTRY["branches"].get(repo, ["main"]):
        base = info["consumers"][repo + "@" + branch]["sha"]
        if branch != "main":
            git("target", "fetch", "--depth=1", "origin", f"refs/heads/{branch}")
            require(git("target", "rev-parse", "FETCH_HEAD") == base, "Release moved")
        if repo in ("finite", "xo-nixpkg"):
            observer = info["records"]["xo-node" if repo == "xo-nixpkg" else "finite-uki"]
            try:
                attempt(repo, branch, base, "observe", observer, weekly)
            except Exception as e:
                print("Observer failed", e, file=sys.stderr)
                errors.append("observe")
        for ident, w in WATCHES.items():
            if w["repo"] != repo:
                continue
            item = info["records"][key(w, branch)]
            if item["status"] == "UNKNOWN":
                errors.append(key(w, branch))
            if not item["eligible"] or (publish and not weekly and not item["changed"]):
                continue
            try:
                changes = attempt(repo, branch, base, ident, item, weekly)
                if changes:
                    proposals.append(dict(id=ident, branch=branch, files=changes))
            except Exception as e:
                print("Failed verification", ident, e, file=sys.stderr)
                errors.append(key(w, branch))
    if not errors:
        value = status(info, repo)
        if (Path("target") / WARN).read_text() != value:
            proposals.append(dict(id="warnings", branch="main", files={WARN: value}))
    OUT.parent.mkdir(exist_ok=True)
    data = dict(repo=repo, source=digest(info), proposals=proposals)
    OUT.write_text(json.dumps(data, indent=2) + "\n")
    message = f"Draft publication enabled: {publish}. Candidates: " + str([p["id"] for p in proposals])
    print(message)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            print(message, "\n\nFailed checks:", errors, file=f)
    require(not errors, "Incomplete verification: " + ", ".join(errors))
    outputs(publish=str(publish and bool(proposals)).lower(), digest=digest(data))


def validate(data, repo, info):
    check(info, repo)
    require(data["repo"] == repo and data["source"] == digest(info) and
            digest(data) == os.environ["CANDIDATE_DIGEST"], "Stale candidate artifact")
    require(ready(repo), "Shadow week incomplete")
    seen = set()
    for change in data["proposals"]:
        ident, branch, files = change["id"], change["branch"], change["files"]
        require((ident, branch) not in seen and branch in REGISTRY["branches"].get(repo, ["main"]),
                "Unexpected branch or duplicate")
        seen.add((ident, branch))
        if ident == "warnings":
            require(branch == "main" and files == {WARN: status(info, repo)}, "Invalid status")
            head = "decider/retire/warnings-" + digest(files)[:12]
        else:
            w = WATCHES[ident]
            item = info["records"][key(w, branch)]
            require(w["repo"] == repo and item["eligible"] and files
                    and set(files) <= set(w["edit"]), "Unauthorized edit")
            head = prhead(w, branch)
            if ident in RECURRING:
                head += "-" + item["fingerprint"][:12]
        for value in files.values():
            require(value is None or isinstance(value, str) and "\0" not in value
                    and len(value.encode()) <= 2_000_000, "Invalid text")
        base = info["consumers"][repo + "@" + branch]["sha"]
        require(api(f"repos/closure-labs/{repo}/git/ref/heads/{branch}")["object"]["sha"] == base,
                "Target moved. Collect again.")
        change.update(base=base, head=head)
    return data


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        prepare(target(), snapshot())
    elif sys.argv[1:] == ["validate"]:
        info = snapshot()
        result = validate(json.loads(OUT.read_text()), target(), info)
        Path("verified.json").write_text(json.dumps([info, result]))
    else:
        sys.exit("Expected prepare or validate")
