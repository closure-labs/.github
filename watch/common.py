"""Shared policy. Snapshot data is never a command, filename or repo selector."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import tomllib

ROOT = Path(__file__).resolve().parents[1]
CENTRAL = "closure-labs/.github"
STATUS = "upstream-status"
REGISTRY = tomllib.loads((ROOT / "registry.toml").read_text())
WATCHES = {w["id"]: w for w in REGISTRY["watch"]}
WORKERS = {"foundation", "finite", "maestro", "xo-nixpkg", "libvhdi-nixpkg"}
# libvhdi-nixpkg uses Git SHA-256, the other consumers use SHA-1.
SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
RECURRING = {"libvhdi-release", "xo-libvhdi"}
BOT = "cl-decider[bot]"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def api(path, data=None, method="POST"):
    """Retry transient reads only. Do not retry ambiguous writes."""
    cmd = ["gh", "api", path]
    if data is not None:
        cmd += ["--method", method, "--input", "-"]
    for n in range(3):
        try:
            result = subprocess.run(cmd, input=None if data is None else json.dumps(data),
                                    text=True, capture_output=True, timeout=65)
        except subprocess.TimeoutExpired:
            if data is not None or n == 2:
                raise
        else:
            if not result.returncode:
                return json.loads(result.stdout)
            if data is not None or n == 2 or not re.search(r"HTTP (429|5\d\d)|timeout", result.stderr):
                raise RuntimeError(f"GitHub API {path.split('?')[0]}: {result.stderr[:180]}")
        time.sleep(2 ** (n + 1))


def content(repo, path, rev):
    value = api(f"repos/{repo}/contents/{path}?ref={rev}")
    require(value["type"] == "file" and value["encoding"] == "base64", "Expected regular file")
    return base64.b64decode(value["content"]).decode()


def snapshot():
    return json.loads(content(CENTRAL, "snapshot.json", STATUS))


def refs(w):
    return w.get("all", []) + w.get("any", []) + w.get("related", [])


def url(ref):
    kind, name = ref.split(":", 1)
    if kind == "gitlab":
        return "https://gitlab.com/" + name.replace("#", "/-/issues/")
    if kind == "patchwork":
        return f"https://patchwork.libcamera.org/patch/{name}/"
    if kind == "node":
        return "https://nodejs.org/dist/index.json"
    if kind in ("version", "tag", "head"):
        return "https://github.com/" + name + ("/commits" if kind == "head" else "/tags")
    part = {"issue": "/issues/", "search": "/pulls?q=is%3Apr+is%3Aopen+"}.get(kind, "/pull/")
    return "https://github.com/" + name.replace("#", part).replace("@", "/commit/")


def outputs(**values):
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            for key, val in values.items():
                require("\n" not in val and "\r" not in val, "Invalid job output")
                print(f"{key}={val}", file=f)


def gate(w, evidence):
    expected = dict(pr="MERGED", release="RELEASED", issue="CLOSED", gitlab="CLOSED",
                    tag="VERSION", version="VERSION", node="VERSION", head="HEAD",
                    commit="PRESENT", patchwork="MERGED", search="OPEN")
    def ok(ref):
        return states.get(ref) == expected.get(ref.split(":")[0], "NEVER")
    states = {e["ref"]: e["status"] for e in evidence}
    if len(states) != len(evidence):
        return False
    required, choices = w.get("all", []), w.get("any", [])
    return (bool(required or choices)
            and all(ok(k) for k in required)
            and (not choices or any(ok(k) for k in choices)))


def key(w, branch="main"):
    return w["id"] + ("" if branch == "main" else "@" + branch)


def prhead(w, branch="main"):
    return "decider/retire/" + key(w, branch).replace("@", "-")


def validate():
    require(REGISTRY["schema"] == 1 and len(WATCHES) == len(REGISTRY["watch"]), "Registry conflict")
    for name, w in WATCHES.items():
        require(re.fullmatch("[a-z0-9-]+", name) and SHA.fullmatch(w["introduced"]), name)
        require(w["verify"] and refs(w) and w["priority"] in ("critical", "high", "medium"), name)
        require(not w.get("edit") or w["repo"] in WORKERS, name)
        require(len(refs(w)) == len(set(refs(w))), "Duplicate reference: " + name)
        require(len(w["introduced"]) == (64 if w["repo"] == "libvhdi-nixpkg" else 40), name)
        for p in w.get("edit", []) + [w["location"]]:
            require(re.fullmatch(r"[\w./+-]+", p) and not p.startswith(("/", ".git/", ".github/"))
                    and ".." not in p.split("/"), p)
        for ref in refs(w):
            require(re.fullmatch(
                r"(?:(?:pr|issue|release|gitlab):[\w.-]+/[\w.-]+#[1-9]\d*|"
                r"(?:version|tag|head):[\w.-]+/[\w.-]+|search:[\w.-]+/[\w.-]+#[\w.-]+|"
                r"commit:[\w.-]+/[\w.-]+@(?:[a-f0-9]{40}|[a-f0-9]{64})|patchwork:[1-9]\d*|node:lts)", ref), ref)


validate()
