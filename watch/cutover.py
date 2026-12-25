"""Remove reviewed legacy schedules in a checkout after a successful shadow week."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

from common import WORKERS, api, now, require

# Bind the entire reviewed job, not just its title or cron. Re-review changes
# before disabling a schedule that might have acquired new responsibilities.
# Finite's upstream-health remains the signed Dakota resolution freshness gate.
SCHEDULES = {
    "finite": {
        "dakota-uki-watch": ("'41 9 * * *'", "def31c9d5fdd0e2b697e3b56691d3bbd05354a6883ace52c30ff2ba029288e05"),
        "update-determinate-nix": ('"29 9 * * 1"', "62088062cf3a9f4629799bf980a6ea656d7a0fda53e89ebd842df96408e7d745"),
    },
    "libvhdi-nixpkg": {
        "update-check": ("'15 5 * * *'", "64d0079051102094cd06b64f09d351e8efd2d032a36a52399c5756b4f070734f"),
    },
    "foundation": {
        "chromium-wayland": ("'17 11 * * *'", "e3c36916cf806749b0cb23c9cfde257e6f2507021a758a101ff8c1a11362d36d"),
    },
}


def ready(repo):
    """Require a successful scheduled main run for each of the previous 7 UTC dates."""
    name = repo.removeprefix("closure-labs/")
    require(name in WORKERS, "Unknown upstream worker")
    today = now().date()
    dates = {today - timedelta(days=i) for i in range(1, 8)}
    response = api(f"repos/closure-labs/{name}/actions/workflows/upstream-watch.yml/runs"
                   f"?branch=main&event=schedule&created={min(dates)}..{max(dates)}&per_page=100")
    runs = response["workflow_runs"]
    require(response["total_count"] == len(runs), "Incomplete shadow run history")
    successes = set()
    for run in runs:
        if run["event"] != "schedule" or run["head_branch"] != "main":
            continue
        when = datetime.fromisoformat(run["created_at"])
        require(when.tzinfo is not None, "Missing run time zone")
        day = when.astimezone(timezone.utc).date()
        if day not in dates:
            continue
        if run["status"] != "completed" or run["conclusion"] != "success":
            return False
        successes.add(day)
    return successes == dates


def remove_schedule(content, cron, digest):
    before = f"on:\n  schedule:\n    - cron: {cron}\n  workflow_dispatch:\n"
    after = "on:\n  workflow_dispatch:\n"
    if content.count(after) == 1:
        original = content.replace(after, before)
    else:
        require(content.count(before) == 1, "Unexpected workflow triggers")
        original = content
    require(sha256(original.encode()).hexdigest() == digest, "Review changed legacy workflow")
    return original.replace(before, after)


def manual_test(content):
    # Finite has a regression assertion binding the exact legacy trigger set.
    for old, new in [
        ("test_weekly_and_manual_checks_only_run_the_backport_watcher",
         "test_manual_check_only_runs_the_backport_watcher"),
        ("self.assertEqual(set(workflow[True]), {'schedule', 'workflow_dispatch'})",
         "self.assertEqual(set(workflow[True]), {'workflow_dispatch'})"),
    ]:
        require(content.count(old) + content.count(new) == 1, "Review changed Finite trigger test")
        content = content.replace(old, new)
    return content


def cutover(root):
    root = root.resolve(strict=True)
    repo = root.name
    require(repo in SCHEDULES, "No legacy schedules to retire in this repository")
    require(ready(repo), "Seven consecutive successful scheduled UTC days are required")
    edits = {}

    def stage(relative, transform, *args):
        path = root / relative
        require(path.resolve(strict=True) == path and path.is_file(), "Expected a regular file")
        original = path.read_bytes()
        updated = transform(original.decode(), *args).encode()
        if updated != original:
            edits[path] = (original, updated)

    for name, spec in SCHEDULES[repo].items():
        stage(f".github/workflows/{name}.yml", remove_schedule, *spec)
    if repo == "finite":
        stage("tests/ci/native-backport-watch.py", manual_test)
    try:
        for path, (_, updated) in edits.items():
            path.write_bytes(updated)
    except BaseException:
        for path, (original, _) in edits.items():
            path.write_bytes(original)
        raise
    return [str(path.relative_to(root)) for path in edits]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="Path to ../finite, ../foundation or ../libvhdi-nixpkg")
    for changed in cutover(parser.parse_args().checkout):
        print(changed)
