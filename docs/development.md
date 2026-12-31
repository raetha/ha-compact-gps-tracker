# Development

## Layout

| Path | What |
| --- | --- |
| `custom_components/compact_gps_tracker/` | The integration: `compact.py` (the batch format), `device.py` (one dongle's state, restored across restarts), `config_flow.py` (name a dongle, get its webhook address), the entity platforms |
| `tests/` | pytest with Home Assistant's test harness (100% line coverage); `tests/encode.py` builds test batches |
| `custom_components/compact_gps_tracker/quality_scale.yaml`, `scripts/check_quality_scale.py` | The quality scale assessment and its check (`docs/quality-scale.md`) |
| `docs/protocol.md`, `scripts/compact_sender.py` | The format and webhook for other senders, and a reference sender in Python; `tests/test_protocol.py` checks both against the decoder |
| `scripts/release.py` | Changelog checks, test-build versions, release notes and the release zip, for CI |

## How a batch flows

The dongle posts the batch as base64 text (`text/plain`) to `/api/webhook/<id>` or Home Assistant Link's cloudhook address for it: the cloud relays a body as a UTF-8 string, which binary wouldn't survive. `__init__.py` reads at most 64 KB (`MAX_BODY`: a 48 KB log chunk as base64 text), decodes it (`compact.py`, `decode_body`, documented at the top of that file and of the encoder, `components/compact_gps_uplink/compact.h` in esphome-freematics), hands the records to the dongle's `CompactGpsDevice`, and answers 200, which the dongle takes as the batch's acknowledgement; the answer's body is empty unless requests wait for the dongle (`CompactGpsDevice.requests`, set by the switches in `switch.py`), a letter each (`const.py`, `REQUEST_*`): a request to stay awake, clear the log or restart is sent once (`REQUESTS_ONCE`), one for the log or a firmware update with every answer until the log has arrived or the dongle runs the image. A body whose first byte is 2 is a chunk of the log instead (`compact.py`, `LogChunk`), which `logs.py` (`LogStore`) writes to `<config>/compact_gps_tracker/<entry ID>/` as a `.part` file, in order: the dongle's previous file, then its current one; a chunk out of turn gets 409, with where to go on (`@<file>,<offset>`) when an upload is under way; without it the dongle begins again. An upload always begins with the previous file at offset 0: if one of that file (same size) is under way, the 409's body says where to go on (`@<file>,<offset>`), so an upload survives the dongle sleeping between wakes (`LogStore._size1`); a chunk whose file byte has 0x80 set (`LogChunk.fresh`) begins again regardless. The last one replaces the kept files, turns the request off and posts a notification with links signed for the rest of the day the files are kept (`LogView`, `/api/compact_gps_tracker/<entry ID>/<file>`, behind the login), after which the files are deleted; a restart deletes unfinished uploads and an expired log, and links a kept one again (400 for a batch it can't read, so the dongle's log shows something's wrong). The device takes records newer than the last it took, in order, updates its state, fires trip events, tells its entities to write their states once, and saves its state 30 seconds later (at once on unload).

## Setup and testing

```sh
uv venv --python 3.14 .venv
uv pip install -r requirements_test.txt --python .venv/bin/python
.venv/bin/ruff check custom_components tests scripts && .venv/bin/ruff format --check custom_components tests scripts
.venv/bin/mypy
.venv/bin/pytest tests --cov=custom_components/compact_gps_tracker --cov-fail-under=100
python3 scripts/markdown.py --check $(git ls-files '*.md')
python3 scripts/release.py check
python3 scripts/check_quality_scale.py
```

`pytest-homeassistant`'s version is the Home Assistant release the tests run on. A fix comes with a test that fails without it. The oldest Home Assistant supported (`hacs.json`) and the newest beta are tested by hand at each full review ([audits.md](audits.md) says how).

## Changelog

`CHANGELOG.md`'s `[Unreleased]` section is release notes for people using the integration, not a development log.

- **One line per paragraph or list item**, in every Markdown file: the renderer wraps it. CI checks it (`scripts/markdown.py --check`; without `--check` it joins the lines).
- **Never edit an already-released section**; CI compares them with `main`'s. The one exception is a version on `main` without a tag (its release didn't publish).
- **Describe the net difference for a user, not the journey**: something broken and fixed within one unreleased cycle gets no `Fixed` entry.
- **Changes with no user-facing effect** (dependencies, tooling, CI) go under `### Internal`, last.
- **Credit contributors:** a change taken from someone's pull request, or a fix they gave in an issue, names them in its line: `thanks to @login ([#N](link))`.

## Versioning

Semantic versioning. A new entity or option is a minor bump, a fix a patch; before 1.0.0, a change that breaks an existing setup is a minor one too. `dev` holds the expected next version in `manifest.json`: the first change after a release that users get moves it, and a later one that calls for more raises it. Changes users don't get don't move it.

## Branches and releases

| Branch | What goes there | What a push does |
| --- | --- | --- |
| `main` | Releases only: one squash-merged pull request per release. Never pushed to directly. | Releases the version if it has no tag yet, with the zip the Marketplace installs; deletes test builds; resets `dev` (sync-dev). |
| `dev` | Adopted work, and Dependabot's updates. `[Unreleased]` is kept current here. | Publishes a test build when what ships changed. |
| `try/<topic>` | Experiments that may be dropped. Branched from `dev`. | Nothing by itself: open a pull request into `dev` (never a draft) to run CI. |

Day to day:

1. Small, safe changes go straight to `dev`; anything else goes on a `try/<topic>` branch with a pull request into `dev`, squash-merged once CI is green. Either way the `[Unreleased]` line comes with the change, the checks above pass, and CI on `dev` is looked at after the push.
2. The owner installs the test build through the Marketplace's pre-release option.
3. `dev` stays releasable: a change that needs the owner's decision first waits on its `try/` branch.

Releasing (the owner decides when):

1. A review per [audits.md](audits.md).
2. On a branch from `dev`, `scripts/bump_version.sh X.Y.Z` dates the changelog section and updates the compare links.
3. Open the release pull request into `main`, titled "Compact GPS Tracker X.Y.Z", with the new changelog section as its body.
4. The owner squash-merges it. CI tags `X.Y.Z` (no leading "v"), publishes the release, deletes the test builds, and resets `dev` to `main`.

No tags are pushed by hand.

### What CI does

`.github/workflows/build.yml`, on every push and pull request (and by hand from the Actions tab):

- hassfest and HACS validation.
- `scripts/release.py check`: `CHANGELOG.md` has `[Unreleased]`; into and on `main`, also a dated section for the manifest's version; released sections match `main`'s.
- The Markdown line check, ruff, mypy with Home Assistant core's strict settings, and the tests at 100% line coverage.
- `scripts/check_quality_scale.py` ([quality-scale.md](quality-scale.md)).
- `CI passed`: a gate job that passes only when every check above did, the one status check the `main` ruleset requires.

Then, on `main`, the release and sync-dev jobs; on `dev`, the test build. `tests/test_workflows.py` checks permissions on every job, actions pinned to commit SHAs, no `${{ }}` inside `run:` scripts, credentials dropped, and `CI passed` depending on every check job.

### Test builds

A push to `dev` that changes `custom_components/` or `hacs.json` since the last test build publishes a GitHub pre-release tagged `<expected next version>-dev.<n>` (right after a release, `<next patch>-dev.<n>`), its zip's manifest stamped with that version and the `[Unreleased]` section as its notes. `<n>` counts test builds of that version. Older test builds are deleted. To publish one anyway, run the Build workflow by hand on `dev`.

### Repository settings

The owner sets these:

- **Settings → Rules → Rulesets:** one for `main`, enforcement **Active**: no deletion, no force pushes, a pull request before merging, squash only, no required approvals, **Require status checks:** `CI passed`; **Require code scanning results:** CodeQL.
- **Settings → Branches:** a classic branch protection rule for `dev`: nothing required, deletions not allowed, **force pushes allowed** (sync-dev resets `dev` after a release).
- **Settings → General → Pull Requests:** squash merging only; **Automatically delete head branches** on.
- **Settings → Advanced Security:** CodeQL's default setup, Dependabot alerts and security updates, secret scanning with push protection, private vulnerability reporting.

## Dependencies

Dependabot proposes updates weekly into `dev` (`.github/dependabot.yml`): GitHub Actions (pinned to full commit SHAs, version in a comment) and the pins in `requirements_test.txt`. Nothing here ships: the integration has no requirements of its own.

## Audits

A "full review" follows the checklist at the top of [audits.md](audits.md), and is recorded there.
