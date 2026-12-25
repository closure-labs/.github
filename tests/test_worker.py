from datetime import timedelta
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import publish
import worker
from common import BOT, WATCHES, digest, now, refs
from signals import status

REPO = "libvhdi-nixpkg"
BASE = "a" * 64
ID = "libvhdi-release"


def sample():
    records = {}
    for ident, w in WATCHES.items():
        if w["repo"] != REPO:
            continue
        ev = [{"ref": r, "status": "VERSION" if r.startswith("tag:") else "OPEN", "value": "20270101"}
              for r in refs(w)]
        records[ident] = dict(id=ident, repo=REPO, branch="main", policy=digest(w), evidence=ev,
                              eligible=ident == ID, status="UPDATE_AVAILABLE", fingerprint="b" * 64)
    return dict(schema=1, time=now().isoformat(), consumers={REPO+"@main": {"sha": BASE}}, records=records)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.info = sample()
        self.item = self.info["records"][ID]
        self.change = dict(id=ID, branch="main", files={"default.nix": "new content"})
        self.data = dict(repo=REPO, source=digest(self.info), proposals=[self.change])
        env = patch.dict(os.environ, GITHUB_REPOSITORY="closure-labs/"+REPO, GITHUB_REF="refs/heads/main",
                         GITHUB_EVENT_NAME="schedule", GITHUB_RUN_ID="99", GITHUB_SHA=BASE)
        env.start()
        self.addCleanup(env.stop)

    def validate(self, ready=True, base=BASE):
        with patch("worker.ready", return_value=ready), patch("worker.api", return_value={"object":{"sha":base}}), \
                patch.dict(os.environ, CANDIDATE_DIGEST=digest(self.data)):
            return worker.validate(self.data, REPO, self.info)

    def test_valid(self):
        self.assertEqual(worker.target(), REPO)
        self.assertEqual(self.validate()["proposals"][0]["head"], "decider/retire/libvhdi-release-bbbbbbbbbbbb")

    def test_no_shadow_or_drift(self):
        with self.assertRaises(ValueError):
            self.validate(False)
        with self.assertRaises(ValueError):
            self.validate(base="b"*64)
        with patch.dict(os.environ, CANDIDATE_DIGEST="wrong"):
            with self.assertRaises(ValueError):
                worker.validate(self.data, REPO, self.info)

    def test_unknown(self):
        self.item["evidence"][0]["status"] = "UNKNOWN"
        with self.assertRaises(ValueError):
            worker.check(self.info, REPO)
        self.item["status"] = "UNKNOWN"
        with self.assertRaises(ValueError):
            status(self.info, REPO)

    def test_stale(self):
        self.info["time"] = (now() - timedelta(hours=36)).isoformat()
        with self.assertRaises(ValueError):
            worker.check(self.info, REPO)

    def test_block_foreign_workflows_and_binary(self):
        for files in [{".github/workflows/run.yml": ""}, {"../default.nix": ""}, {"default.nix":"\0"}]:
            self.change["files"] = files
            with self.assertRaises(ValueError):
                self.validate()

    def test_real_diff_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            def git(*args):
                subprocess.run(["git", *args], cwd=path, check=True, capture_output=True)
            git("init")
            (path/"keep").write_text("previous")
            (path/"delete").write_text("previous")
            git("add", ".")
            git("-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-m", "base")
            (path/"keep").write_text("new")
            (path/"delete").unlink()
            self.assertEqual(worker.diff(path, ["keep", "delete"]), {"keep": "new", "delete":None})
            (path/"delete").symlink_to("keep")
            with self.assertRaises(ValueError):
                worker.diff(path, ["keep", "delete"])

    def test_no_duplicate(self):
        self.validate()
        with patch("publish.api", return_value=[{"state":"closed"}]) as api:
            publish.proposal(REPO, self.change, self.info)
        self.assertEqual(api.call_count, 1)

    def test_publish_draft(self):
        self.validate()
        requests = []
        def api(url, data=None):
            requests.append((url, data))
            if "/pulls?" in url or "/matching-refs" in url:
                return []
            if "/ref/heads" in url:
                return {"object":{"sha":BASE}}
            if "recursive=1" in url:
                return {"truncated":False, "sha":"tree",
                        "tree":[dict(path="default.nix", type="blob", mode="100644")]}
            if url.endswith("/pulls"):
                self.assertTrue(data["draft"])
                return {"user":{"login":BOT}, "draft":True, "html_url":"example",
                        "base":{"sha":BASE}, "head":{"sha":"new"}}
            return {"sha":"new"}
        with patch("publish.api", side_effect=api):
            publish.proposal(REPO, self.change, self.info)
        self.assertEqual([url.split("/")[-1] for url, data in requests if data],
                         ["trees", "commits", "refs", "pulls"])

    def test_rebuild_warning_is_semantic(self):
        before = status(self.info, REPO)
        self.info["time"] = "later"
        self.assertEqual(status(self.info, REPO), before)
        self.assertFalse(json.loads(before)["waits"])

    def test_fork(self):
        with patch.dict(os.environ, GITHUB_REPOSITORY="other/"+REPO):
            with self.assertRaises(ValueError):
                worker.target()
