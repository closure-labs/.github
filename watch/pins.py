"""Extract actual pins without running any code from monitored repositories."""
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from common import SHA, WATCHES, digest, require


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], text=True, capture_output=True,
                          errors="replace", timeout=120, check=True).stdout


def revision(node):
    sha = node.get("rev") or parse_qs(urlsplit(node["url"]).query)["rev"][0]
    require(SHA.fullmatch(sha), "Invalid locked revision")
    return sha


def flake(lock, *parts):
    nodes = lock["nodes"]
    def lookup(path, depth=0):
        require(depth < 20, "Cyclic follows")
        key = lock["root"]
        for part in path:
            value = nodes[key]["inputs"][part]
            key = lookup(value, depth + 1) if isinstance(value, list) else value
        return key
    return revision(nodes[lookup(parts)]["locked"])


def read_pins(repo, read):
    def load(path):
        return json.loads(read(path))

    if repo == "finite":
        pins = {name: load(f"sources/{path}.json")["version"] for name, path in (
            ("community", "dakota-community-nix"), ("determinate", "dakota-determinate-successor"),
            ("legacy", "determinate-nix"), ("importer", "native-bootc"))}
        return dict(pins, dakota=load("sources/dakota.json")["release"],
                    foundation=load("sources/foundation.json")["rev"])
    if repo == "foundation":
        lock = load(".tack/pins.lock.json")
        return {k: revision(lock[k]) for k in ("home-manager", "nixpkgs", "nixpkgs-weekly",
                                              "nixpkgs-desktop", "chatgpt-desktop") if k in lock}
    if repo == "maestro":
        lock = load("flake.lock")
        return {"nixpkgs": flake(lock, "nixpkgs"), "determinate": flake(lock, "determinate", "nix"),
                "xo": revision(load(".tack/pins.lock.json")["xo-nixpkg"])}
    if repo == "xo-nixpkg":
        source = load("nix/sources/xen-orchestra.json")
        nodes = load("flake.lock")["nodes"]
        pin = re.search(r"archive/([a-f0-9]{64})\.tar\.gz", nodes["libvhdi-nixpkg"]["locked"]["url"])
        return dict({k: revision(v) for k, v in source["channels"].items()},
                    libvhdi=pin[1], node=load("nix/sources/node-lts.json")["major"])
    if repo == "libvhdi-nixpkg":
        return {"libvhdi": re.search(r'version = "(\d{8})";', read("default.nix"))[1]}
    return {}


def inspect(directory, branch, repo):
    sha = git(directory, "rev-parse", branch).strip()
    require(SHA.fullmatch(sha), "Invalid checkout")
    read = lambda p: git(directory, "show", f"{sha}:{p}")
    paths = set(git(directory, "ls-tree", "--name-only", "-r", sha).splitlines())
    pins = read_pins(repo, read)
    # Record tracked bytes. Do not read symlink targets from a working directory.
    files = {}
    for w in WATCHES.values():
        if w["repo"] == repo:
            files[w["id"]] = digest({p: read(p) if p in paths else None
                                     for p in {w["location"], *w.get("edit", [])}})
    return {"sha": sha, "pins": pins, "files": files}


def discover(directory, branch, repo):
    args = ["git", "-C", str(directory), "grep", "-I", "-i", "-E",
            r"(work.?around|\bbackport\b|remove (when|once)|overrideAttrs|fetchpatch|"
            r"github\.com/[^ /]+/[^ /]+/(pull|issues)/[0-9]+|substituteInPlace)",
            branch, "--", "*.nix", "*.sh", "*.py", "*.toml", "*.md", "*.yml",
            ":(exclude)archive/**", ":(exclude)automation/decisions/**"]
    result = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=120)
    require(result.returncode in (0, 1), "Discovery failed")
    items = {}
    for line in result.stdout.splitlines():
        _, path, text = line.split(":", 2)
        items[digest([repo, path, text.strip()])[:20]] = f"{repo}/{path}"
    for path in git(directory, "ls-tree", "--name-only", "-r", branch).splitlines():
        if path.endswith((".patch", ".diff")):
            items[digest([repo, path])[:20]] = f"{repo}/{path}"
    return items
