"""Read public upstream metadata. Consumer sources are data only."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.request
from urllib.parse import quote

from common import (CENTRAL, RECURRING, REGISTRY, ROOT, SHA, WATCHES, api, digest, gate,
                    key, now, prhead, refs, require, snapshot, url)


def uptrail(waits, folder, refresh):
    text = "".join(f'[[wait]]\nref = "github:{name}"\nuntil = "{until}"\nnote = "{ref}"\n'
                   for ref, (name, until) in waits.items())
    (folder / "uptrail.toml").write_text(text)
    cmd = ["uptrail", "check", str(folder), "--json", "--write"]
    proc = subprocess.run(cmd + (["--refresh"] if refresh else []), capture_output=True, text=True, timeout=1200)
    require(proc.returncode in (0, 1, 2) and proc.stdout, "Uptrail failed: " + proc.stderr[:180])
    (folder / "results.json").write_text(proc.stdout)
    result = {}
    for row in json.loads(proc.stdout):
        ref = row["note"]
        name, condition = waits[ref]
        require(row["reference"] == name and row["until"] == condition, "Unexpected Uptrail row")
        # Canonicalize the output so a successful API fallback doesn't
        # look like a new signal. Uptrail includes prereleases, so confirm
        # its release candidates with GitHub's stable-release ancestry test.
        if row["error"]:
            continue
        if row["detail"] == "closed without merging" and condition != "closed":
            status, value = "DECLINED", "closed"
        elif row["status"] == "OPEN":
            status, value = "OPEN", "open"
        elif row["status"] == "READY" and condition in ("closed", "merged") and row["detail"] == condition:
            status, value = condition.upper(), condition
        else:
            continue
        result[ref] = {"status": status, "value": value}
    return result


def nvchecker(versions, folder):
    config = '[__config__]\noldver = "old.json"\nnewver = "versions.json"\n'
    for ref, name in versions.items():
        config += (f'["{ref}"]\nsource = "github"\ngithub = "{name}"\nuse_max_tag = true\n'
                   "include_regex = 'v?[0-9]+(\\.[0-9]+)+'\n")
    (folder / "versions.toml").write_text(config)
    target = folder / "versions.json"
    target.unlink(missing_ok=True)
    subprocess.run(["nvchecker", "-c", str(folder / "versions.toml")],
                   check=False, capture_output=True, timeout=180)
    data = json.loads(target.read_text())["data"] if target.exists() else {}
    result = {}
    for ref in versions:
        version = data.get(ref, {}).get("version", "")
        if re.fullmatch(r"v?\d+(\.\d+)+", version):
            result[ref] = {"status": "VERSION", "value": version}
    return result


def tools(sources, folder, refresh):
    """Run independently. Missing tools and partial results fall back per reference."""
    folder.mkdir(parents=True, exist_ok=True)
    waits, versions = {}, {}
    for ref in sorted(sources):
        kind, name = ref.split(":", 1)
        if kind in ("pr", "issue", "release"):
            waits[ref] = (name, {"issue": "closed", "pr": "merged", "release": "released"}[kind])
        if kind == "version":
            versions[ref] = name
    result = {}
    for tool, entries, flags in ((uptrail, waits, [refresh]), (nvchecker, versions, [])):
        if entries:
            try:
                result.update(tool(entries, folder, *flags))
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                print(f"{tool.__name__}: {error}", file=sys.stderr)
    return result


def external(ref):
    # No GitHub credential is forwarded to other hosts.
    with urllib.request.urlopen(ref, timeout=25) as response:
        return response.read(4_000_000).decode()


def extra(ref):
    kind, name = ref.split(":", 1)
    if kind == "patchwork":
        page = external(url(ref))
        state = re.search(r"<th>State</th>\s*<td>([^<]+)</td>", page)
        require(state, "Unrecognized Patchwork response")
        value = state[1].strip()
        return ("MERGED" if value == "Accepted" else "OPEN"), value
    if kind == "gitlab":
        path, num = name.split("#")
        source = f"https://gitlab.com/api/v4/projects/{quote(path, safe='')}/issues/{num}"
        issue = json.loads(external(source))
        require(issue["iid"] == int(num) and issue["state"] in ("opened", "closed"), "Invalid issue")
        return ("CLOSED" if issue["state"] == "closed" else "OPEN"), issue["state"]
    if kind == "node":
        rows = json.loads(external(url(ref)))
        version = max((r["version"] for r in rows if r["lts"] and re.fullmatch(r"v\d+\.\d+\.\d+", r["version"])), key=lambda v: tuple(map(int, v[1:].split("."))))
        return "VERSION", version
    if kind in ("pr", "issue", "release"):
        repo, number = name.split("#")
        endpoint = "issues" if kind == "issue" else "pulls"
        obj = api(f"repos/{repo}/{endpoint}/{number}")
        require(obj["number"] == int(number) and obj["state"] in ("open", "closed"), "Wrong object")
        if kind == "issue":
            require("pull_request" not in obj, "Expected an issue")
            return obj["state"].upper(), obj["state"]
        # GitHub may set merge_commit_sha on unmerged PRs for trial merges.
        require(type(obj["merged"]) is bool, "Invalid merge status")
        if not obj["merged"]:
            return ("DECLINED" if obj["state"] == "closed" else "OPEN"), obj["state"]
        require(obj["state"] == "closed", "Unexpected open merged PR")
        if kind == "pr":
            return "MERGED", "merged"
        commit = obj["merge_commit_sha"]
        require(SHA.fullmatch(commit) and obj["merged_at"], "Missing merge commit")
        releases = api(f"repos/{repo}/releases?per_page=30")
        # Match Uptrail's earliest containing release, excluding drafts
        # and prereleases. Only tag-only projects may fall back to tags.
        tags = sorted((r["published_at"], r["tag_name"]) for r in releases
                      if r["prerelease"] is False and r["draft"] is False
                      and r["published_at"] >= obj["merged_at"])
        candidates = [tag for _, tag in tags]
        if not releases:
            tags = api(f"repos/{repo}/tags?per_page=30")
            candidates = [r["name"] for r in reversed(tags)
                          if re.fullmatch(r"\d{8}|v?\d+\.\d+\.\d+", r["name"])]
        for tag in candidates:
            compare = api(f"repos/{repo}/compare/{commit}...{quote(tag, safe='')}?per_page=1")
            require(compare["status"] in ("ahead", "identical", "diverged", "behind"), "Bad comparison")
            if compare["status"] in ("ahead", "identical"):
                return "RELEASED", tag
        return "MERGED", "no containing release found"
    if kind in ("tag", "version"):
        tags = api(f"repos/{name}/tags?per_page=100")
        pattern = {"libyal/libvhdi": r"\d{8}", "projectbluefin/dakota": r"stable-\d{8}"}.get(name, r"v?\d+\.\d+\.\d+")
        return "VERSION", max((t["name"] for t in tags if re.fullmatch(pattern, t["name"])),
                              key=lambda s: tuple(map(int, re.findall(r"\d+", s))))
    if kind == "search":
        repo, term = name.split("#")
        rows = api("search/issues?q=" + quote(f"repo:{repo} is:pr is:open {term} in:title"))
        require(not rows.get("incomplete_results"), "Incomplete search")
        numbers = sorted({int(i["number"]) for i in rows["items"]})
        return ("OPEN" if numbers else "WAITING"), ",".join(map(str, numbers))
    if kind == "commit":
        repo, rev = name.split("@")
        require(api(f"repos/{repo}/commits/{rev}")["sha"] == rev, "Commit mismatch")
        return "PRESENT", rev
    if kind == "head":
        sha = api(f"repos/{name}/commits?per_page=1")[0]["sha"]
        require(SHA.fullmatch(sha), "Bad SHA")
        return "HEAD", sha
    raise ValueError("No tool result")


def observe(sources, folder, refresh=False):
    try:
        data = tools(sources, folder, refresh)
    except Exception as error:
        print(f"Tool failure: {error}", file=sys.stderr)
        data = {}
    def fetch(ref):
        try:
            status, value = extra(ref)
            return ref, {"status": status, "value": value}
        except Exception as error:
            print(f"{ref}: {error}", file=sys.stderr)
            return ref, {"status": "UNKNOWN", "value": ""}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        data.update(pool.map(fetch, sorted(r for r in sources if data.get(r, {}).get('status', 'UNKNOWN') == 'UNKNOWN')))
    return {ref: {"ref": ref, **data[ref]} for ref in sorted(sources)}


def recurring_pull(repo, branch, head):
    """A new version gets a fresh head. Any open proposal takes precedence."""
    path = f"repos/closure-labs/{repo}/pulls"
    pattern = re.compile(re.escape(head) + r"-[0-9a-f]{12}")
    for state in ("open", "closed"):
        latest = None
        for page in range(1, 101):
            rows = api(f"{path}?state={state}&base={branch}&sort=updated&direction=desc&per_page=100&page={page}")
            for row in rows:
                source = row["head"]
                if ((source.get("repo") or {}).get("full_name") != f"closure-labs/{repo}"
                        or not pattern.fullmatch(source["ref"])):
                    continue
                require(row["state"] == state, "Unexpected PR state")
                if state == "open":
                    return row
                if not latest or (row["closed_at"], row["number"]) > (latest["closed_at"], latest["number"]):
                    latest = row
            if len(rows) < 100 or (latest and rows[-1]["updated_at"] < latest["closed_at"]):
                if state == "open":
                    break
                return latest
        else:
            raise ValueError("Exceeded proposal pagination limit")


def pulls(repo, branch):
    by_head = {}
    for w in WATCHES.values():
        if w["repo"] != repo or not w.get("edit"):
            continue
        ident, head = w["id"], prhead(w, branch)
        if ident in RECURRING:
            pr = recurring_pull(repo, branch, head)
            if pr:
                by_head[ident] = {"number": int(pr["number"]), "state": pr["state"],
                                  "merged": bool(pr["merged_at"]), "head": pr["head"]["ref"]}
            continue
        # Exact queries also find older closed one-off proposals.
        for name in [head] + (["decider/chromium-wayland-261"] if ident == "foundation-chromium" else []):
            endpoint = f"repos/closure-labs/{repo}/pulls?state=all&base={branch}&head=closure-labs:{name}&per_page=1"
            hits = api(endpoint)
            if hits:
                pr = hits[0]
                by_head[ident] = {"number": int(pr["number"]), "state": pr["state"],
                                  "merged": bool(pr["merged_at"])}
                break
    return by_head


def consumer(repo, branch, folder, local, week):
    import pins
    if local:
        directory = local / repo
        ref = "HEAD" if branch == "main" else "origin/" + branch
    else:
        directory = folder / f"{repo}-{branch}"
        subprocess.run(["git", "clone", "-q", "--depth=1", "--no-checkout", "--branch", branch,
                        f"https://github.com/closure-labs/{repo}.git", directory],
                       check=True, capture_output=True, timeout=240)
        ref = "HEAD"
    pin = pins.inspect(directory, ref, repo)
    discovery = pins.discover(directory, ref, repo) if week and branch == "main" else {}
    pin["prs"] = pulls(repo, branch)
    return pin, discovery


def lock_proof(w, pin):
    # Exact ancestry handles Tack tarballs and SHA-pinned inputs that Uptrail's
    # standard flake adapter cannot parse. Divergent histories require fixtures.
    info = {"foundation-activation": ("nix-community/home-manager", 10320, "home-manager"),
            "maestro-boost": ("NixOS/nixpkgs", 601518, "nixpkgs")}.get(w["id"])
    if not info:
        return None
    repo, number, name = info
    pr = api(f"repos/{repo}/pulls/{number}")
    if not pr["merged"]:
        return None
    commit, rev = pr["merge_commit_sha"], pin["pins"][name]
    require(SHA.fullmatch(commit) and SHA.fullmatch(rev), "Invalid revision")
    status = api(f"repos/{repo}/compare/{commit}...{rev}?per_page=1")["status"]
    return {"name": name, "revision": rev, "contains": status in ("ahead", "identical")}


def record(w, branch, data, pin, previous):
    ident = w["id"]
    ev = [] if w.get("dormant") else [data[r] for r in sorted(refs(w))]
    item = {"id": ident, "repo": w["repo"], "branch": branch, "evidence": ev,
            "policy": digest(w), "eligible": False, "changed": False}
    if w.get("dormant"):
        return dict(item, status="DORMANT")
    if not pin or any(e["status"] == "UNKNOWN" for e in ev):
        return dict(item, status="UNKNOWN")
    locked = lock_proof(w, pin)
    if locked:
        item["lock"] = locked
    pr = pin["prs"].get(ident)
    fingerprint = digest([ev, pin["pins"], pin["files"][ident], digest(w)])
    item.update(fingerprint=fingerprint, changed=previous.get("fingerprint") != fingerprint, pr=pr)
    if pr:
        # A rejection applies to the reviewed fingerprint. A different
        # release can still be proposed, but never compete with an open PR.
        if pr["state"] == "open":
            return dict(item, status="PR_OPEN")
        if ident not in RECURRING:
            return dict(item, status="RETIRED" if pr["merged"] else "BLOCKED")
        if not pr["merged"] and pr["head"] == prhead(w, branch) + "-" + fingerprint[:12]:
            return dict(item, status="BLOCKED")
    required, choices = w.get("all", []), w.get("any", [])
    signals = {data[ref]["status"] for ref in required + choices}
    state = next((s for s in ("RELEASED", "MERGED") if s in signals), "OPEN")
    ready = gate(w, ev)
    if ready:
        if locked and locked["contains"]:
            state = "LOCKED"
        elif signals == {"CLOSED"}:
            state = "CLOSED"
        elif state == "OPEN" and previous.get("fingerprint") not in (None, fingerprint):
            state = "UPDATE_AVAILABLE"
        item["eligible"] = bool(w.get("edit"))
    if ident in RECURRING:
        current = pin["pins"]["libvhdi"]
        if ident == "libvhdi-release":
            tag = data["tag:libyal/libvhdi"]["value"]
            require(re.fullmatch(r"\d{8}", tag) and re.fullmatch(r"\d{8}", current), "Invalid release date")
            newer = tag > current
        else:
            head = data["head:closure-labs/libvhdi-nixpkg"]["value"]
            require(re.fullmatch("[0-9a-f]{64}", head) and re.fullmatch("[0-9a-f]{64}", current),
                    "Expected libvhdi-nixpkg SHA-256 revisions")
            newer = head != current
        item["eligible"] = item["eligible"] and newer
        state = "UPDATE_AVAILABLE" if item["eligible"] else "OPEN"
    if ident.startswith("finite-nix-"):
        name = ident.removeprefix("finite-nix-")
        version = next(e["value"].lstrip("v") for e in ev if e["ref"].startswith("tag:"))
        newer = tuple(map(int, version.split("."))) > tuple(map(int, pin["pins"][name].split(".")))
        if newer:
            state = "UPDATE_AVAILABLE"
        # A newer tag triggers the actual release fixtures even for independently
        # backported fixes with no upstream merge event.
        item["eligible"] = newer and (name != "legacy" or item["eligible"])
    if (any(data[r]["status"] == "DECLINED" for r in required)
            or (choices and all(data[r]["status"] == "DECLINED" for r in choices))):
        state = "BLOCKED"
    return dict(item, status=state)


def collect(args, previous):
    selected = [w for w in WATCHES.values() if (not args.repo or w["repo"] == args.repo)
                and (not args.monitor or w["id"] == args.monitor)]
    require(selected, "No matching monitor")
    sources = {r for w in selected if not w.get("dormant") for r in refs(w)}
    data = observe(sources, args.out / "tools", args.refresh)
    failures = [r for r in sources if data[r]["status"] == "UNKNOWN"]
    info = {"schema": 1, "time": now().isoformat(), "source": os.environ.get("GITHUB_SHA", ""),
            "records": {}, "consumers": {}, "failures": failures,
            "discovery": previous.get("discovery", [])}
    week = args.refresh or not previous.get("discovered") or now().weekday() == 0
    info["discovered"] = previous.get("discovered")
    repos = {w["repo"] for w in selected}
    if week and not args.repo and not args.monitor:
        listing = []
        for page in range(1, 101):
            rows = api(f"orgs/closure-labs/repos?per_page=100&type=public&page={page}")
            listing.extend(rows)
            if len(rows) < 100:
                break
        else:
            raise ValueError("Exceeded organization repository pagination limit")
        repos.update(r["name"] for r in listing if r["size"] and not r["archived"])
        info["repositories"] = sorted(r["name"] for r in listing)
    else:
        info["repositories"] = previous.get("repositories", sorted(repos))
    discovery = {}
    with tempfile.TemporaryDirectory() as temp:
        for repo in sorted(repos):
            require(re.fullmatch(r"[\w.-]+", repo) and repo not in (".", ".."), "Invalid repo")
            for branch in REGISTRY["branches"].get(repo, ["main"]):
                target = repo + "@" + branch
                try:
                    pin, new = consumer(repo, branch, Path(temp), args.local, week)
                    discovery.update(new)
                    info["consumers"][target] = pin
                except Exception as e:
                    failures.append(target)
                    print(f"Consumer {target}: {e}", file=sys.stderr)
                    pin = None
                for w in selected:
                    if w["repo"] != repo:
                        continue
                    ident = key(w, branch)
                    old = previous.get("records", {}).get(ident, {})
                    try:
                        item = record(w, branch, data, pin, old)
                    except Exception as e:
                        failures.append(ident)
                        print(f"{ident}: {e}", file=sys.stderr)
                        item = record(w, branch, data, None, old)
                    if item["status"] == "UNKNOWN" and old:
                        item["lastGood"] = old.get("lastGood", old["status"])
                    info["records"][ident] = item
    if week:
        baseline = set(json.loads((ROOT / "inventory.json").read_text()))
        info["discovery"] = sorted({path for k,path in discovery.items() if k not in baseline})
        info["discovered"] = info["time"] if not failures else None
        (args.out / "inventory.json").write_text(json.dumps(sorted(discovery), indent=2)+"\n")
    info["failures"] = sorted(set(failures))
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=os.getenv("FILTER_REPO", ""))
    parser.add_argument("--monitor", default=os.getenv("FILTER_ID", ""))
    parser.add_argument("--refresh", action="store_true", default=os.getenv("REFRESH") == "true")
    parser.add_argument("--local", type=Path, help="Use existing sibling checkouts for consumer pins")
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    if args.previous:
        prev = json.loads(args.previous.read_text())
    elif os.getenv("GITHUB_ACTIONS") == "true":
        branches = api(f"repos/{CENTRAL}/git/matching-refs/heads/upstream-status")
        prev = snapshot() if any(r["ref"] == "refs/heads/upstream-status" for r in branches) else {}
    else:
        prev = {}
    info = collect(args, prev)
    (args.out / "snapshot.json").write_text(json.dumps(info, indent=2, sort_keys=True)+"\n")
    from report import dashboard
    report = dashboard(info)
    (args.out / "dashboard.md").write_text(report)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(report)
    print(len(info["records"]), "checks. Failed lookups:", info["failures"])
