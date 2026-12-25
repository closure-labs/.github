"""Small semantic snapshots, never network lookups during Nix evaluation."""
import json
from common import WATCHES, digest, gate, require


def status(info, repo):
    waits = []
    for ident, w in WATCHES.items():
        if w["repo"] != repo:
            continue
        item = info["records"][ident]
        require(item["policy"] == digest(w) and item["status"] != "UNKNOWN", "Incomplete warning inputs")
        if item["status"] in ("RETIRED", "DORMANT", "BLOCKED"):
            continue
        event = [r for r in item["evidence"] if r["status"] in ("CLOSED", "RELEASED", "MERGED")
                 and r["ref"] in w.get("all", []) + w.get("any", [])]
        if not event or not gate(w, item["evidence"]):
            continue
        fixed = {"kind": "review", "detail": event[0]["status"].lower() + " upstream"}
        if ident == "foundation-yq":
            fixed = {"kind": "pkg", "pkg": "yq-go", "input": "nixpkgs", "version": "4.55.1"}
        elif ident in ("maestro-boost", "foundation-activation"):
            proof = item.get("lock", {})
            if not proof.get("contains"):
                continue
            fixed = {"kind": "revision", "input": proof["name"], "revision": proof["revision"]}
        waits.append({"location": w["location"], "ref": event[0]["ref"].split(":", 1)[1],
                      "note": w["verify"], "fixed": fixed})
    return json.dumps({"version": 1, "waits": waits}, indent=2, sort_keys=True) + "\n"
