"""Offline upstream API, tool and consumer policy fixtures."""
import json
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import collect
import common


def event(ref, status, value=""):
    return {"ref": ref, "status": status, "value": value}


def record(ident, rows, previous=None, pr=None, **pins):
    consumer = {"pins": pins, "files": {ident: "tracked"}, "prs": {ident: pr}}
    data = {row["ref"]: row for row in rows}
    return collect.record(common.WATCHES[ident], "main", data, consumer, previous or {})


class CollectTests(unittest.TestCase):
    def test_independent_nvchecker_when_uptrail_unavailable(self):
        wait = "pr:NixOS/nix#16722"
        version = "version:libcamera-org/libcamera"

        def invoke(cmd, **kwargs):
            if cmd[0] == "uptrail":
                raise FileNotFoundError("missing")
            self.assertEqual(cmd[0], "nvchecker")
            file = Path(cmd[-1])
            config = tomllib.loads(file.read_text())
            self.assertEqual(config[version]["github"], "libcamera-org/libcamera")
            (file.parent / config["__config__"]["newver"]).write_text(
                json.dumps({"data": {version: {"version": "v0.8.1"}}}))

        with (tempfile.TemporaryDirectory() as directory,
              patch("collect.subprocess.run", side_effect=invoke),
              patch("collect.extra", return_value=("OPEN", "open")) as fallback, patch("builtins.print")):
            rows = collect.observe({version, wait}, Path(directory))
            fallback.assert_called_once_with(wait)
            self.assertEqual(rows[version], event(version, "VERSION", "v0.8.1"))
            self.assertEqual(list(rows), sorted(rows))

    def test_uptrail_partial_failure_and_stable_release_confirmation(self):
        defs = [("pr", "merged", "UNKNOWN", "closed without merging", False),
                ("pr", "merged", "READY", "merged", False),
                ("issue", "closed", "READY", "closed", False),
                ("issue", "closed", "UNKNOWN", "timeout", True),
                ("release", "released", "READY", "in v1.0.0-rc1", False)]
        rows = [dict(note=f"{kind}:a/b#{i}", reference=f"a/b#{i}", until=until,
                     status=status, detail=detail, error=error)
                for i, (kind, until, status, detail, error) in enumerate(defs, 1)]
        proc = subprocess.CompletedProcess([], 2, json.dumps(rows), "")
        with (tempfile.TemporaryDirectory() as directory,
              patch("collect.subprocess.run", return_value=proc) as run,
              patch("collect.extra", return_value=("OPEN", "open")) as fallback):
            data = collect.observe({row["note"] for row in rows}, Path(directory), refresh=True)
            self.assertIn("--refresh", run.call_args.args[0])
            self.assertEqual({call.args[0] for call in fallback.call_args_list},
                             {"issue:a/b#4", "release:a/b#5"})
            self.assertEqual(data["pr:a/b#1"], event("pr:a/b#1", "DECLINED", "closed"))
            self.assertEqual(data["pr:a/b#2"], event("pr:a/b#2", "MERGED", "merged"))
            self.assertEqual(data["issue:a/b#3"], event("issue:a/b#3", "CLOSED", "closed"))

    def test_closed_without_merge_never_checks_release(self):
        pr = dict(number=1, state="closed", merged=False, merge_commit_sha="a" * 40)
        for kind in ("pr", "release"):
            with patch("collect.api", return_value=pr) as api:
                self.assertEqual(collect.extra(kind + ":a/b#1"), ("DECLINED", "closed"))
                self.assertEqual(api.call_count, 1)

    def test_first_stable_release_containing_the_merge(self):
        pr = dict(number=1, state="closed", merged=True, merged_at="2026-02-01", merge_commit_sha="a" * 40)
        valid = dict(tag_name="v1.0.0", published_at="2026-03-01", prerelease=False, draft=False)
        releases = [dict(valid, tag_name="v2.0.0", published_at="2026-04-01"), valid,
                    dict(valid, draft=True), dict(valid, prerelease=True), dict(valid, published_at="2025-01-01")]
        with patch("collect.api", side_effect=[pr, releases, {"status": "behind"}, {"status": "ahead"}]) as api:
            self.assertEqual(collect.extra("release:a/b#1"), ("RELEASED", "v2.0.0"))
            self.assertIn("...v1.0.0?", api.call_args_list[2].args[0])
            self.assertIn("...v2.0.0?", api.call_args_list[3].args[0])
        with patch("collect.api", side_effect=[pr, [dict(valid, prerelease=True)]]):
            self.assertEqual(collect.extra("release:a/b#1")[0], "MERGED")

    def test_tag_only_release_and_sha256(self):
        pr = dict(number=1, state="closed", merged=True, merged_at="2026-02-01", merge_commit_sha="1" * 64)
        with patch("collect.api", side_effect=[pr, [], [{"name": "20261130"}], {"status": "identical"}]):
            self.assertEqual(collect.extra("release:a/b#1"), ("RELEASED", "20261130"))
        for length in (39, 40, 41, 63, 64, 65):
            self.assertEqual(bool(common.SHA.fullmatch("f" * length)), length in (40, 64))

    def test_patchwork_and_gitlab_are_not_github_pr_signals(self):
        with patch("collect.external", return_value="<th>State</th>\n<td>Accepted</td>"):
            self.assertEqual(collect.extra("patchwork:29065")[0], "MERGED")
        with patch("collect.external", return_value='{"iid":4581,"state":"closed"}') as external:
            self.assertEqual(collect.extra("gitlab:qemu-project/qemu#4581")[0], "CLOSED")
            self.assertIn("qemu-project%2Fqemu/issues/4581", external.call_args.args[0])

    def test_transient_timeout_retries_only_reads(self):
        timeout = subprocess.TimeoutExpired(["gh"], 1)
        with patch("common.subprocess.run", side_effect=[timeout, subprocess.CompletedProcess([], 0, "[]")]), \
                patch("common.time.sleep"):
            self.assertEqual(common.api("repos/a/b/pulls"), [])
        with patch("common.subprocess.run", side_effect=timeout) as run, self.assertRaises(subprocess.TimeoutExpired):
            common.api("repos/a/b/pulls", {"title": "draft"})
        self.assertEqual(run.call_count, 1)


class ProposalTests(unittest.TestCase):
    @staticmethod
    def proposal(number, head, state="open", merged=False, repo="closure-labs/libvhdi-nixpkg"):
        return dict(number=number, head=dict(ref=head, repo=dict(full_name=repo)), state=state,
                    merged_at="2026" if merged else None, closed_at=f"2026-01-{number:02}", updated_at="2026-02-01")

    def test_any_open_proposal_on_later_page_takes_precedence(self):
        prefix = "decider/retire/libvhdi-release-"
        valid = self.proposal(2, prefix + "a" * 12)
        page = [self.proposal(1, prefix + "a" * 12, repo="fork/libvhdi-nixpkg"),
                self.proposal(1, prefix + "A" * 12)] + [self.proposal(1, prefix + "a" * 13)] * 98
        with patch("collect.api", side_effect=[page, [valid]]) as api:
            props = collect.pulls("libvhdi-nixpkg", "main")
            self.assertEqual(props["libvhdi-release"]["number"], 2)
            self.assertIn("state=open", api.call_args.args[0])
            self.assertIn("page=2", api.call_args.args[0])

    def test_latest_closed_includes_merges(self):
        prefix = "decider/retire/libvhdi-release-"
        closed = [self.proposal(1, prefix + "a" * 12, state="closed"),
                  self.proposal(2, prefix + "b" * 12, state="closed", merged=True)]
        with patch("collect.api", side_effect=[[], closed]):
            item = collect.pulls("libvhdi-nixpkg", "main")["libvhdi-release"]
            self.assertTrue(item["merged"])
            self.assertEqual(item["number"], 2)

    def test_one_off_exact_head_query(self):
        with patch("collect.api", return_value=[]) as api:
            collect.pulls("foundation", "release-0.6")
            heads = [call.args[0] for call in api.call_args_list]
            self.assertTrue(any("head=closure-labs:decider/retire/foundation-yq-release-0.6&" in h for h in heads))
            self.assertTrue(any("head=closure-labs:decider/chromium-wayland-261&" in h for h in heads))

    def test_recurring_release_fingerprints_and_rejection_scope(self):
        rows = [event("issue:libyal/libvhdi#24", "CLOSED", "closed"),
                event("tag:libyal/libvhdi", "VERSION", "20261201"),
                event("release:libyal/libvhdi#25", "OPEN", "open")]
        ident = "libvhdi-release"
        first = record(ident, rows, libvhdi="20260901")
        self.assertTrue(first["eligible"] and first["changed"])
        same = record(ident, reversed(rows), first, libvhdi="20260901")
        self.assertFalse(same["changed"])
        self.assertEqual(same["evidence"], sorted(rows, key=lambda e: e["ref"]))
        rejected = dict(state="closed", merged=False, head="decider/retire/libvhdi-release-" + first["fingerprint"][:12])
        self.assertEqual(record(ident, rows, first, rejected, libvhdi="20260901")["status"], "BLOCKED")
        rows[1]["value"] = "20261202"
        newer = record(ident, rows, first, rejected, libvhdi="20260901")
        self.assertTrue(newer["eligible"] and newer["changed"])
        self.assertFalse(record(ident, rows, first, dict(rejected, state="open"), libvhdi="20260901")["eligible"])
        self.assertFalse(record(ident, rows, first, dict(rejected, merged=True), libvhdi="20261202")["eligible"])

    def test_xo_requires_native_sha256(self):
        rows = [event("pr:libyal/libvhdi#25", "OPEN", "open"),
                event("head:closure-labs/libvhdi-nixpkg", "HEAD", "a" * 64)]
        self.assertTrue(record("xo-libvhdi", rows, libvhdi="b" * 64)["eligible"])
        self.assertFalse(record("xo-libvhdi", rows, libvhdi="a" * 64)["eligible"])
        with self.assertRaises(ValueError):
            record("xo-libvhdi", rows, libvhdi="a" * 40)

    def test_legacy_requires_either_merge_and_a_newer_tag(self):
        rows = [event("pr:NixOS/nix#16722", "DECLINED"), event("pr:NixOS/nix#17084", "OPEN"),
                event("issue:DeterminateSystems/nix-src#750", "CLOSED"),
                event("tag:DeterminateSystems/nix-src", "VERSION", "v3.10.0")]
        ident = "finite-nix-legacy"
        pending = record(ident, rows, legacy="3.9.0")
        self.assertFalse(pending["eligible"])
        self.assertNotEqual(pending["status"], "BLOCKED")
        rows[1]["status"] = "MERGED"
        self.assertTrue(record(ident, rows, legacy="3.9.0")["eligible"])
        self.assertFalse(record(ident, rows, legacy="3.10.0")["eligible"])

    def test_unavailable_and_dormant_do_not_schedule(self):
        unknown = record("finite-recovery", [event("issue:projectbluefin/dakota#2141", "UNKNOWN")])
        dormant = record("finite-old-boot", [])
        for item in (unknown, dormant):
            self.assertFalse(item["changed"] or item["eligible"])


if __name__ == "__main__":
    unittest.main()
