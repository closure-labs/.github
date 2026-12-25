import os
import unittest
from unittest.mock import patch

from common import CENTRAL, WATCHES
import report


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.info = dict(schema=1, source="a"*40, time="2026-02-03T04:05:06+00:00",
                         records={k: {"id": k} for k in WATCHES})
        env = patch.dict(os.environ, GITHUB_REPOSITORY=CENTRAL, GITHUB_REF="refs/heads/main",
                         GITHUB_SHA=self.info["source"])
        env.start()
        self.addCleanup(env.stop)

    def publish(self, rows):
        with patch("report.dashboard", return_value=report.MARKER+" body"), patch(
                "report.api", side_effect=[[], {"sha":"tree"}, {"sha":"new"}, {}, rows, {}]) as api:
            report.publish(self.info)
            return api.call_args_list

    def test_create_once_even_with_spoofed_marker(self):
        calls = self.publish([{"user":{"login":"visitor"}, "body": report.MARKER}])
        self.assertTrue(calls[-1].args[0].endswith("/issues"))
        self.assertEqual(calls[-1].args[1]["title"], report.TITLE)
        self.assertEqual(calls[2].args[1]["parents"], [])

    def test_no_issue_churn(self):
        calls = self.publish([{"user":{"login":"github-actions[bot]"}, "body": report.MARKER+" body"}])
        self.assertEqual(len(calls), 5)

    def test_change_in_place(self):
        calls = self.publish([{"user":{"login":"github-actions[bot]"}, "body": report.MARKER, "number":3}])
        self.assertTrue(calls[-1].args[0].endswith("/issues/3"))
        self.assertEqual(calls[-1].args[2], "PATCH")

    def test_filtered_rejected(self):
        self.info["records"].clear()
        with self.assertRaises(ValueError):
            report.publish(self.info)
