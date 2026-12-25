"""Cutover is evidence-gated and changes only the reviewed schedule blocks."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "watch"))
import cutover


class Shadow(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(cutover, "now", return_value=datetime(2027, 1, 8, tzinfo=timezone.utc)))
        self.api = self.enterContext(patch.object(cutover, "api"))
        self.week = [dict(event="schedule", head_branch="main", status="completed", conclusion="success",
                          created_at=f"2027-01-{day:02d}T08:00:00Z") for day in range(1, 8)]

    def ready(self, runs):
        self.api.return_value = {"workflow_runs": runs, "total_count": len(runs)}
        return cutover.ready("closure-labs/finite")

    def test_utc_week_with_successful_scheduled_runs(self):
        self.assertTrue(self.ready(self.week))
        self.api.assert_called_once_with(
            "repos/closure-labs/finite/actions/workflows/upstream-watch.yml/runs"
            "?branch=main&event=schedule&created=2027-01-01..2027-01-07&per_page=100")
        self.assertFalse(self.ready(self.week[:-1] + self.week[:1]))
        self.assertFalse(self.ready(self.week[:-1] + [dict(self.week[-1], created_at="2027-01-08T00:00:00Z")]))

    def test_missing_or_unhealthy_day_blocks_migration(self):
        for change in ({"event": "workflow_dispatch"}, {"head_branch": "test"}, {"status": "in_progress"},
                       {"conclusion": "skipped"}, {"conclusion": "failure"}):
            with self.subTest(change=change):
                self.assertFalse(self.ready(self.week[:-1] + [dict(self.week[-1], **change)]))
        self.assertFalse(self.ready(self.week + [dict(self.week[-1], conclusion="cancelled")]))
        self.api.return_value = {"workflow_runs": self.week, "total_count": 8}
        with self.assertRaises(ValueError):
            cutover.ready("foundation")
        with self.assertRaises(ValueError):
            cutover.ready("other/finite")


class Migration(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "finite"
        self.workflows = self.root / ".github/workflows"
        self.workflows.mkdir(parents=True)
        self.test = self.root / "tests/ci/native-backport-watch.py"
        self.test.parent.mkdir(parents=True)
        self.test.write_text("def test_weekly_and_manual_checks_only_run_the_backport_watcher(self):\n"
            "    self.assertEqual(set(workflow[True]), {'schedule', 'workflow_dispatch'})\n")
        self.before = "on:\n  schedule:\n    - cron: '41 9 * * *'\n  workflow_dispatch:\njobs: {}\n"
        self.files = {}
        for name in (*cutover.SCHEDULES["finite"], "upstream-health"):
            path = self.workflows / (name + ".yml")
            path.write_text(self.before)
            self.files[name] = path
        spec = ("'41 9 * * *'", sha256(self.before.encode()).hexdigest())
        self.enterContext(patch.dict(cutover.SCHEDULES, {"finite": dict.fromkeys(cutover.SCHEDULES["finite"], spec)}))
        self.ready = self.enterContext(patch.object(cutover, "ready", return_value=True))

    def test_scoped_idempotent_change(self):
        self.assertEqual(len(cutover.cutover(self.root)), 3)
        for name, path in self.files.items():
            self.assertIn("workflow_dispatch:", path.read_text())
            self.assertEqual("schedule:" in path.read_text(), name == "upstream-health")
        self.assertNotIn("schedule", self.test.read_text())
        self.assertEqual(cutover.cutover(self.root), [])
        self.assertEqual(set(cutover.SCHEDULES), {"finite", "foundation", "libvhdi-nixpkg"})

    def test_no_partial_edits_on_failed_preconditions(self):
        self.ready.return_value = False
        with self.assertRaises(ValueError):
            cutover.cutover(self.root)
        self.ready.return_value = True
        self.files["update-determinate-nix"].write_text(self.before + "# unreviewed job\n")
        with self.assertRaises(ValueError):
            cutover.cutover(self.root)
        self.assertEqual(self.files["dakota-uki-watch"].read_text(), self.before)
        self.assertIn("schedule", self.test.read_text())


if __name__ == "__main__":
    unittest.main()
