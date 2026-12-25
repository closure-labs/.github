"""The only target writer. No target checkout, package evaluation or patch execution."""
import json
import os
from pathlib import Path

from common import BOT, WATCHES, api, key, require
from report import evidence
from worker import RECURRING, target


def prior(root, branch, head, ident):
    names = [head]
    if ident == "foundation-chromium":
        names.append("decider/chromium-wayland-261")
    for name in names:
        if api(f"{root}/pulls?state=all&base={branch}&head=closure-labs:{name}&per_page=1"):
            return True
    if ident in RECURRING or ident == "warnings":
        prefix = head.rsplit("-", 1)[0] + "-"
        page = 1
        while True:
            rows = api(f"{root}/pulls?state=open&base={branch}&per_page=100&page={page}")
            if any(r["head"]["label"].startswith("closure-labs:" + prefix) for r in rows):
                return True
            if len(rows) < 100:
                break
            page += 1
    return False


def proposal(repo, change, info):
    root = "repos/closure-labs/" + repo
    ident, branch, head, base = (change[k] for k in ("id", "branch", "head", "base"))
    if prior(root, branch, head, ident):
        print(f"Respecting existing review for {head}")
        return
    if ident == "warnings":
        title = "Refresh maintainer rebuild warnings"
        body = "Review the grouped upstream signals. This only changes the offline maintainer status file."
    else:
        w = WATCHES[ident]
        item = info["records"][key(w, branch)]
        title = ("Update " if ident in RECURRING else "Retire workaround for ") + w["title"]
        manual = w.get("manual", "Confirm this behavior on the supported deployment and check for regressions.")
        body = (f"**{ident}** · [Original change](https://github.com/closure-labs/{repo}/commit/{w['introduced']})\n\n"
                f"{evidence(item)}\n\n{w['verify']}\n\n### Required before merge\n\n"
                f"- [ ] {manual}\n- [ ] Review the exact diff and required CI results independently.")
    run = os.environ["GITHUB_RUN_ID"]
    body += (f"\n\n[Verification run](https://github.com/closure-labs/{repo}/actions/runs/{run})"
             f" against `{base}` from the {info['time']} collection.\n")
    require(api(f"{root}/git/ref/heads/{branch}")["object"]["sha"] == base, "Base advanced")
    tree = api(f"{root}/git/trees/{base}?recursive=1")
    require(not tree["truncated"], "Incomplete tree")
    original = {e["path"]: e for e in tree["tree"]}
    entries = []
    for path, value in change["files"].items():
        current = original[path]
        require(current["type"] == "blob" and current["mode"] in ("100644", "100755"), "Unsafe path")
        entry = {"path": path, "mode": current["mode"], "type": "blob"}
        entry["sha" if value is None else "content"] = value
        entries.append(entry)
    new_tree = api(f"{root}/git/trees", {"base_tree": tree["sha"], "tree": entries})["sha"]
    require(new_tree != tree["sha"], "Empty diff")
    existing = api(f"{root}/git/matching-refs/heads/{head}")
    sha = next((r["object"]["sha"] for r in existing if r["ref"] == "refs/heads/" + head), None)
    if sha:
        commit = api(f"{root}/git/commits/{sha}")
        require(commit["tree"]["sha"] == new_tree and [p["sha"] for p in commit["parents"]] == [base],
                "Existing branch differs. Maintainer review required.")
    else:
        commit = api(f"{root}/git/commits", {"message": title, "parents": [base], "tree": new_tree})
        sha = commit["sha"]
        api(f"{root}/git/refs", {"ref": "refs/heads/" + head, "sha": sha})
    pr = api(f"{root}/pulls", {"title": title, "head": head, "base": branch, "body": body, "draft": True})
    require(pr["user"]["login"] == BOT and pr["draft"] and pr["head"]["sha"] == sha
            and pr["base"]["sha"] == base, "Draft verification failed")
    print(pr["html_url"])


if __name__ == "__main__":
    info, data = json.loads(Path("verified.json").read_text())
    require(os.environ["APP_SLUG"] + "[bot]" == BOT and target() == data["repo"], "Incorrect installation")
    for change in data["proposals"]:
        proposal(data["repo"], change, info)
