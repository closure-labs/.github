# Closure Labs upstream watch

[Dashboard](https://github.com/closure-labs/.github/issues?q=is%3Aissue+author%3Aapp%2Fgithub-actions+in%3Atitle+Upstream+fixes) · [Snapshot](https://github.com/closure-labs/.github/blob/upstream-status/snapshot.json) · [Runs](https://github.com/closure-labs/.github/actions/workflows/upstream-watch.yml) · [Registry](registry.toml)

The registry links 46 monitors to the commits that introduced the local behavior,
the current consumer paths and the tests required for removal. Foundation is checked
on both `main` and `release-0.6`. Each consumer retains its own release policy.

## What runs

1. At 04:37 UTC, the collector reads public metadata and the exact committed consumer
   pins. It never evaluates the monitored trees. Uptrail checks GitHub issues and
   PRs. nvchecker follows oneTBB, libcamera and sbomnix. A direct GitHub read
   covers tool transport failures. Stable release checks require a merged PR and
   ancestry in a published release or a numeric tag for tag-only projects.
   Dedicated readers handle GitLab, Patchwork, Node LTS, date tags and commit pins.
2. A clean job maintains one bot-authored issue and an orphan `upstream-status`
   branch. The issue changes only when its content changes. The JSON snapshot
   records timestamps, the collector SHA, evidence, pins, pull requests and policy
   fingerprints. Incomplete results retain the prior state as context, report
   `UNKNOWN`, and fail the run. The 90-day artifact includes the machine-readable
   inputs and outputs for both tools.
3. On Mondays and first run, discovery enumerates public repositories, including
   repositories without a worker. It scans tracked patches, source and docs.
   Review new paths, check their history, add relevant records to `registry.toml`
   and refresh `inventory.json` from a complete reviewed artifact. The baseline
   stores hashes of matches so unrelated edits do not create noise. An empty,
   archived or private repository has no scheduled source scan.
4. After 09:00 UTC the five repositories call the pinned reusable workflow. The
   worker refuses stale data (36 hours), moved bases, changed policy and incomplete
   evidence. It runs the target's adapter on a disposable worktree, one ID at a
   time. Changed evidence or pins trigger tests, with weekly retries. Shadow runs
   and forced checks also cover unchanged candidates. Observation and warning
   refresh run daily. A successful check with no changes produces no retirement PR.
5. A separate job rechecks the digest, the latest snapshot, allowed tracked paths,
   branch tips and successful shadow history. It uses the target's Decider App
   to create a branch and a **draft** for each verified change. Only this job
   sees a write token. It never checks out or executes the consumer. The publisher
   checks the App slug, PR author and exact head. It cannot approve, merge, force
   push or replace another contributor's changes.

### Interpreting the results

`OPEN`, `CLOSED`, `MERGED`, `RELEASED` and `LOCKED` describe evidence.
`UPDATE_AVAILABLE` can simply mean the source changed. **Verify** means a
recipe can investigate. Only its successful, nonempty diff can become a draft.
An unresolved lookup blocks publication in that repository. `DORMANT` records
retain history without polling. The dashboard links existing PRs. A declined
proposal blocks another PR for the same retirement. Recurring archive updates
use a new fingerprint for a new candidate, and never compete with an open PR.

| Repository | Automated candidate checks | Independent review |
|---|---|---|
| Finite | Separate community, Dakota Determinate and legacy Nix transfer paths, libcamera and QEMU TPM | Keep unrelated import, KVM, sandbox and retry guards. Require deployment, rollback, sensor and installed boot evidence as applicable. |
| Foundation | Chromium, Home Manager, yq and FFmpeg on each tracked branch | Check actual 1Password packaging and Wayland behavior, desktop profiles and CVE coverage. |
| Maestro | Boost, exception forwarding and build overrides via `ci:upstream` | Review full installed Nix and appliance CI. |
| libvhdi-nixpkg | Archive update, upstream tests, FUSE 3, fixed and dynamic VHDX reads at 4 and 32 GiB | Verify provenance and release qualification. The known broken 20260901 pin stays reproducible. |
| xo-nixpkg | Standalone libvhdi adoption, FUSE 3 and backup permissions | Check all three locked channels, service and restore behavior. |

The remaining records are advisory. A matching word, closed issue or upstream
merge alone cannot establish equivalence for a policy, device, build override
or backup safety guarantee. Review those cases in the dashboard. Each worker
also contains local documentation and focused offline fixtures.

## Installation and cutover

1. Merge the central workflow and check a full manual dry run. Run a full
   collection with `dry_run` cleared to seed the issue and status branch,
   or wait for the first schedule. Filters always imply a dry run. Use
   `refresh` to refresh both the upstream cache and discovery.
2. Review the consumer changes with the repository's authorized workflow
   publisher. Pin both `uses` and `revision` to the same reviewed 40-character
   central commit reachable in this repository. Update both together on upgrades.
   Keep `UPSTREAM_WATCH_ENABLE` unset. Consumers need only Actions, contents
   and pull request read permission for dry runs. The central repository needs
   no cross-repository credentials.
3. Compare seven full UTC days of successful scheduled runs against legacy
   output, including Monday's Finite report. Check artifacts and failure behavior.
   Missing days and failed schedules postpone publication. Run the commands
   below from this repository with clean sibling checkouts. The cutover helper
   verifies the run history and exact legacy definitions, then prepares local
   edits for normal review. It never pushes.

   ```sh
   python3 watch/cutover.py ../finite
   python3 watch/cutover.py ../foundation
   python3 watch/cutover.py ../libvhdi-nixpkg
   ```

   Retire only the two Finite observation crons, Foundation Chromium cron and
   standalone libvhdi update-check cron. Manual dispatch remains. Keep Finite
   signed freshness checks, Node LTS policy and update proposals, XO channel
   updates, Maestro lock intake, releases and security workflows independent.
4. Install `cl-decider` for each participating repository with Contents and Pull
   requests write. Set target variable `DECIDER_CLIENT` (or the same-named
   secret) and secret `DECIDER_KEY`. Confirm the old schedules have handed over.
   Set target variable `UPSTREAM_WATCH_ENABLE=true` independently. A manual
   dispatch defaults to dry. Set `force` and clear `dry_run` for the first
   publishing run after cutover. Manual dispatch also enforces seven days.
5. For rollback, clear the variable, cancel in-flight writers and revert the
   schedule change. Retain the status history. If an interrupted write left
   a branch without a PR, an identical tree and parent can be reused. A different
   branch tip requires maintainer review. Review each draft's remaining checkboxes
   before allowing the repository's own review and release process to proceed.

## Opt-in rebuild warnings

Each consumer commits a small `uptrail.status.json`. The worker groups semantic
changes into a single reviewed snapshot draft. Timestamps and incidental activity
stay out of this file. CI renders these warnings offline after fetching the locked
control inputs. For your maintainer flake, add `github:closure-labs/.github` as
a locked input named `monitor`. Import its module only in a maintainer profile.

```nix
{
  imports = [ inputs.monitor.nixosModules.default ];
  closureLabs.upstream = {
    enable = true;
    source = inputs.foundation.outPath;
    packages.nixpkgs = inputs.foundation.lib.inputs.nixpkgs.legacyPackages.x86_64-linux;
  };
}
```

Use `homeManagerModules.default` for Home Manager. For a direct evaluation,
`inputs.monitor.lib.warnings { source = self.outPath; }` returns strings.
The adapter uses Uptrail's pure evaluator and resolves supported Tack and
flake revisions locally. Supply the actual locked package set to enable package
thresholds such as yq 4.55.1. An unknown package or changed revision stays
silent. Upstream review hints never assert that the workaround can safely go.
Consumer applications and installed appliances have no new default warnings.

## Local verification

Use Python 3.11+, Nix with flakes, Git and an authenticated GitHub CLI.
The following commands never publish.

```sh
PYTHONPATH=watch python3 -m unittest discover -s tests -v
nix flake check --no-write-lock-file
nix build --no-write-lock-file
PATH="$PWD/result/bin:$PATH" python3 watch/collect.py --refresh
python3 watch/collect.py --repo finite --monitor finite-nix-community --local ..
```

For additions, use a unique stable ID and a full source commit. `all` requires
every listed signal, `any` permits competing solutions and `related` adds context.
Only the `edit` allowlist enables a verified recipe. Keep recipes in the target,
bind them to reviewed source, and test both unchanged and failing cases. Changes
to verification policy require updating the consumer pin before publication.
