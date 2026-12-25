"""Render a compact issue, with full evidence retained in the status branch."""
import json
import os
from pathlib import Path
import re

from common import CENTRAL, STATUS, WATCHES, SHA, api, refs, require, url

MARKER = "<!-- closure-labs/upstream-watch:v1 -->"
TITLE = "Upstream fixes and workaround retirement"
BASE = "https://github.com/"


def text(value):
    return re.sub(r"[^a-zA-Z0-9 _./@:+#-]", "?", str(value))[:130].replace("@", " @ ")


def evidence(item):
    links = []
    for row in item["evidence"]:
        source = row["ref"]
        require(source in refs(WATCHES[item["id"]]), "Foreign source")
        kind, name = source.split(":", 1)
        info = row["status"]
        if info in ("HEAD", "VERSION", "PRESENT", "RELEASED"):
            info = text(row["value"])[:28]
        links.append(f"[{name.split('/')[-1]} {text(info)}]({url(source)})")
    return " · ".join(links)


def dashboard(info):
    body = [MARKER, "## Upstream fixes and workaround retirement", "",
            f"[Latest snapshot]({BASE}{CENTRAL}/blob/{STATUS}/snapshot.json) · "
            f"[Collection runs]({BASE}{CENTRAL}/actions/workflows/upstream-watch.yml) · "
            f"[Verification policy]({BASE}{CENTRAL}/blob/main/registry.toml)", "",
            "Merged and released describe upstream progress. A draft still needs independent review and the listed checks.",
            ""]
    if info["failures"]:
        body += ["**Incomplete collection** " + ", ".join(f"`{text(f)}`" for f in sorted(info["failures"])), ""]
    for target, pin in sorted(info["consumers"].items()):
        repo, branch = target.split("@")
        if not pin["pins"]:
            continue
        values = ", ".join(f"{text(k)} `{text(v)[:14] if SHA.fullmatch(str(v)) else text(v)}`" for k, v in sorted(pin["pins"].items()))
        link = f"{BASE}closure-labs/{repo}/actions/workflows/upstream-watch.yml"
        body += [f"- [{target}]({link}) — {values}"]
    body += ["", "| Consumer | Progress | Upstream | Verification |",
             "|---|---|---|---|"]
    for name, item in sorted(info["records"].items()):
        w = WATCHES[item["id"]]
        repo = BASE + "closure-labs/" + w["repo"]
        state = text(item["status"])
        if item["eligible"]:
            state += " · verify"
        if item.get("lastGood"):
            state += " (previous " + text(item["lastGood"]) + ")"
        if item.get("pr"):
            n = int(item["pr"]["number"])
            state += f" [#{n}]({repo}/pull/{n})"
        link = f"{repo}/blob/{item['branch']}/{w['location']}"
        source = f"**{w['title']}** [{name}]({link}) [history]({repo}/commit/{w['introduced']})"
        review = w["verify"] + " " + w.get("manual", "")
        body += [f"| {source} | {state} | {evidence(item)} | {review} |"]
    body += ["", "### Weekly discovery", "",
             f"Scanned {len(info['repositories'])} public repositories including empty repositories in the census.",
             f"{len(info['discovery'])} new paths need classification. See the latest inventory artifact.", ""]
    body.extend(f"- `{text(path)}`" for path in info["discovery"][:50])
    return "\n".join(body) + "\n"


def publish(info):
    require(os.environ["GITHUB_REPOSITORY"] == CENTRAL and os.environ["GITHUB_REF"] == "refs/heads/main",
            "Only central main can publish")
    require(info["source"] == os.environ["GITHUB_SHA"] and info["schema"] == 1, "Snapshot source mismatch")
    require({v["id"] for v in info["records"].values()} == set(WATCHES), "Filtered snapshot")
    root = f"repos/{CENTRAL}"
    matches = api(f"{root}/git/matching-refs/heads/{STATUS}")
    parent = next((r["object"]["sha"] for r in matches if r["ref"] == f"refs/heads/{STATUS}"), None)
    if parent:
        require(api(f"{root}/commits/{parent}")["commit"]["committer"]["date"] <= info["time"],
                "Newer collection already published")
    tree = api(f"{root}/git/trees", {"tree": [
        {"path": "snapshot.json", "mode": "100644", "type": "blob",
         "content": json.dumps(info, indent=2, sort_keys=True) + "\n"}]})
    commit = api(f"{root}/git/commits", {"message": "Refresh upstream observations",
                 "parents": [parent] if parent else [], "tree": tree["sha"]})
    if parent:
        api(f"{root}/git/refs/heads/{STATUS}", {"sha": commit["sha"], "force": False}, "PATCH")
    else:
        api(f"{root}/git/refs", {"sha": commit["sha"], "ref": f"refs/heads/{STATUS}"})
    for page in range(1, 101):
        rows = api(f"{root}/issues?creator=github-actions%5Bbot%5D&state=all&per_page=100&page={page}")
        for row in rows:
            if (row["user"]["login"] == "github-actions[bot]" and "pull_request" not in row
                    and (row.get("body") or "").startswith(MARKER)):
                body = dashboard(info)
                if row["body"] != body:
                    api(f"{root}/issues/{int(row['number'])}", {"body": body}, "PATCH")
                return
        if len(rows) < 100:
            api(f"{root}/issues", {"title": TITLE, "body": dashboard(info)})
            return
    raise ValueError("Dashboard lookup exceeded page limit")


if __name__ == "__main__":
    publish(json.loads(Path("out/snapshot.json").read_text()))
