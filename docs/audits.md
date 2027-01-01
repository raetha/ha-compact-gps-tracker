# Audits

Quality, security and housekeeping reviews. Repeat when the owner asks for a full review, and before every release; record each one below, newest first.

## Checklist for a full review

1. **Open pull requests**, Dependabot's especially (`gh api "repos/raetha/ha-compact-gps-tracker/pulls?state=open"`; sessions have the REST API, not GraphQL): read each diff, check its CI, check action pins against their tags (`git ls-remote https://github.com/<owner>/<action> refs/tags/<tag>`).
2. **Pins:** pytest-homeassistant (its version is the Home Assistant release the tests run), ruff, mypy (the release Home Assistant core pins), the actions; hassfest's `master` pin moves only when its `hassfest/` folder changed. Check PyPI directly (`https://pypi.org/pypi/<package>/json`): `pip index` on the system Python hides releases that need Python 3.14.
3. **Security:** read Dependabot's alerts (`gh api "repos/raetha/ha-compact-gps-tracker/dependabot/alerts?state=open"`); sessions can't read code scanning or secret scanning alerts: ask the owner. Run CodeQL locally (the `python-security-and-quality` and `actions-security-and-quality` suites) over a copy of the tracked files. The webhook ID never reaches a log, diagnostics redact it and carry no coordinates, and the webhook answers with an empty 202.
4. **Checks:** everything in `CLAUDE.md` → "Validate", with 100% coverage.
5. **The contract with the dongle:** `compact.py` here and `tests/compact.py` in raetha/esphome-freematics differ only in their docstrings.
6. **Data and load, measured:** the webhook still answers with an empty 202 (200 to a log chunk) or a letter per waiting request, nothing added makes the dongle send more or more often, and a batch is handled once without blocking (time it: `COMPACT_GPS_BENCH=1 pytest tests/test_load.py -s`). Nothing touches a file, or hashes, searches or compresses a file's content, on the event loop: read every such call (`is_file`, `stat`, `open`, `hashlib`, `zlib`...) back to its caller, since Home Assistant's own checks miss `is_file` and computing. Any protocol idea is weighed with the dongle's measured costs per batch (esphome-freematics' configurations.md and audits): on LTE the request costs dwarf the records, so the body format pays only where it saves real bytes.
7. **Quality scale:** `python3 scripts/check_quality_scale.py`, then the review in `docs/quality-scale.md`.
8. **Entity model:** against Home Assistant's current developer guidance (state and attributes, naming, categories); every name through `strings.json`, identical to `translations/en.json`.
9. **Upstream:** Home Assistant releases since the last review (webhook, cloud, device_tracker, event platform changes), and the tests against the newest beta (`pytest-homeassistant`'s beta, in a virtual environment of its own) and the oldest version `hacs.json` allows (`pytest-homeassistant-custom-component` 0.13.375 for 2026.10, on a copy of the repository: a `pytest_homeassistant` package that hands on its `common` and `syrupy`, and an autouse fixture that takes `enable_custom_integrations`).
10. **Docs:** README and `docs/development.md` match the code (intervals, entity names, the automation example); the `[Unreleased]` section reads as release notes.
11. **Leftovers:** compatibility kept for test builds before the first release, settings for rules nobody selected, comments that tell history.
12. **Record it:** a dated section below, and changelog lines for anything users notice.

## 2026-12-31: full review

Asked for by the owner, together with ESPHome for Freematics' (its `docs/audits.md`): the whole integration on `dev` (3a8b85c, 0.2.0 and one change to the tests since), every step of `repo-review` and of the checklist above, all of the code read again.

1. **Pull requests and pins:** none open. Everything is at its newest: pytest-homeassistant 2026.12.4, ruff 0.17.8, mypy 2.5.0, checkout 7.0.1, setup-python 7.1.0, hacs/action 22.5.0; hassfest's folder is unchanged since its pin. The integration has no requirements of its own.
2. **Security:** CodeQL 2.27.7 (Python and Actions security-and-quality suites): nothing. Dependabot: no open alerts. pip-audit names orjson 3.13.0 and Pillow 13.0.0 in the test environment: both are Home Assistant's own pins, to be raised there. The webhook ID, firmware key and local address reach no log; diagnostics redact the webhook ID, MAC address and VIN and carry no coordinates; the uploaded log is served behind the login. Code scanning and secret scanning alerts: for the owner to look at.
3. **Correctness, fixed:** three bugs, each with a test that fails on the code before. Live tracking stayed on for good when a batch of repeats was the last thing a dongle sent on a trip (the entity's timer ran out early and wasn't set again). A record dated far ahead moved the newest time taken there, so every later one was dropped as a repeat, and one centuries ahead failed the request. A log chunk sent again while the first was still being written was written twice. CI on `dev` since 0.2.0 was green.
4. **Tests and tooling:** 130 tests at 100% line coverage, ruff, mypy, and the markdown, release and quality scale checks pass. They pass on Home Assistant 2027.1.0b0 too, and on 2026.10.4, the oldest version `hacs.json` allows: since the tests moved to `pytest-homeassistant`, CI no longer runs that one, so step 9 above says how. `compact.py` and the dongle's `tests/compact.py` differ only in their docstrings.
5. **Performance, measured:** 40 records (the most a dongle sends) in 13 ms, 2,000 in 33 ms (14 and 41 ms on 12-29). Every file access and computation was read back to its caller: none on the event loop. The answers to the dongle are unchanged, so it sends and receives not a byte more.
6. **Quality scale:** all 54 rules covered, Platinum, each comment still true. **Entity model:** unchanged since 12-29.
7. **Upstream:** Home Assistant 2026.12.4 is the newest release. In 2027.1.0b0 the webhook, file upload, binary sensor and config entry flow code is the same; device tracker's old constants are deprecated (not used here), and a malformed address in the network settings no longer raises. The developer blog couldn't be reached from the session; the beta's tests show no deprecation from this integration.
8. **Translations:** `strings.json` and `translations/en.json` are identical, and every name comes from them.
9. **Docs, fixed:** the development guide had no branch table, setup, testing, changelog rules, release steps or list of what CI does, and its settings left out the code scanning rule; `CLAUDE.md` still spoke of the first release's `DRAFT` and said sessions can't read Dependabot's alerts. The protocol page says what happens to a record from the future. The README is true of the code.
10. **Leftovers, fixed:** two comments with old sizes and Home Assistant Link's old name, and the clean-up of two switches only test builds before 0.1.0 had.
11. **Refactoring:** none worth doing. `device.py` is the largest file, at about 700 lines of one class with one job.
12. **The product as users run it:** no screens of its own beyond Home Assistant's forms, so accessibility and screenshots don't apply; no new diagnostics from a real install were at hand.
13. **repo-workflow:** branches, rulesets, `dev`'s protection, merge settings, badges, workflows and files match the skill, apart from the guide's gaps above. For the owner: the branches `try/protocol-docs` and Dependabot's for hassfest can be deleted.
14. **Before a release:** 0.2.1 (fixes only). Nothing blocks it.

**Open, for the owner:** Home Assistant answers a webhook it doesn't know with an empty `200`, which a dongle takes as "arrived". So a batch posted while Home Assistant starts, before the integration has loaded, is lost. Closing that needs an answer only the integration gives, and a dongle that waits for it: a change to both repositories. Done on 2027-01-01, for 0.3.0: a batch that was taken is answered with `202`, and the dongle waits for that (ESPHome for Freematics 0.2.0).

## 2026-12-29: final review before 0.2.0

Asked for by the owner to release the fixes the HACS review asked for ([hacs/default#17014](https://github.com/hacs/default/pull/17014#pullrequestreview-6540465955)). The whole integration on `dev`, every step of this checklist and of `repo-review`. Of the dongle's repository only the contract was checked: it isn't being released.

- **HACS review, fixed:** an uploaded firmware image was searched, hashed and deflated on the event loop (`firmware.py`), and a log upload's end looked for its files there (`logs.py`, also when a kept log is linked again after a restart). All of it now runs in the executor, and the files' names are passed on. A test for each fails on the code before. Every other file access and computation in the integration was read back to its caller: none left on the event loop. The earlier reviews missed these, so step 6 above now asks for it.
- **Pull requests and pins:** Dependabot's habluetooth 10.0.1 (#9) fails every test, as documented in `requirements_test.txt`: held, and `dependabot.yml` ignores 10 and later until pytest-homeassistant-custom-component (0.13.375, still its newest) works with it. ruff 0.17.8, mypy 2.5.0 (core's pin), the actions and hassfest are at their newest.
- **Security:** CodeQL 2.27.7 (Python and Actions security-and-quality suites): nothing. Workflow permissions, pins and `persist-credentials` as they should be. The new sensor's value is in diagnostics, with nothing private in it. Alerts: ask the owner.
- **Correctness:** ruff, mypy, the tests at 100% coverage, the markdown, release and quality scale checks. CI on `dev` since 0.1.0 was green.
- **Tests and tooling, fixed:** `scripts/bump_version.sh` couldn't read the changelog's compare link (it ends in `dev`, the script looked for `HEAD`); it has a test now, on the repository's own changelog. `mypy.ini` named a script that doesn't exist.
- **The contract with the dongle:** `compact.py` and the dongle's `tests/compact.py` differ only in their docstrings; its encoder sends extra 24 (outside temperature) as this reads it.
- **Data and load, measured:** 40 records in 14 ms, 2,000 in 41 ms (27 and 72 ms on 12-17, another machine). A 1.2 MB image takes 76 ms to check and compress, one at the 7 MB limit 367 ms, now off the event loop. The answers to the dongle are unchanged.
- **Quality scale:** all 54 rules covered, Platinum. A comment still named the OBD reading request, which is gone: fixed.
- **Entity model and translations:** Outside temperature is an entity of its own with a device class, unit and state class, made once a dongle sends vehicle values; `strings.json` and `translations/en.json` are identical.
- **Upstream:** Home Assistant 2026.12.4 changes nothing this uses since 2026.12.2. Of the developer blog's December posts, none needs a change here.
- **Docs, fixed:** the development guide named the old class, folder and OBD requests; the protocol page left extra 24 out of a trip stop's list; the contributing page named the old integration; the README linked the dongle's crash detection page on `dev`, now `main`.
- **Leftovers, refactoring:** nothing found worth doing.
- **The product as users run it:** the largest image, above. Accessibility: not applicable, no screens of its own beyond Home Assistant's forms. No new logs or diagnostics from a real install were looked at.
- **repo-workflow:** branches, settings, ruleset, files and the badge row match the skill; no recorded deviations. For the owner: the branches `try/protocol-docs` (released in 0.1.0) and Dependabot's for hassfest (#6, closed) can be deleted.
- **Version:** 0.2.0 holds: a new sensor, and fixes.

## 2026-12-21: the firmware key, after 0.1.0

A review the owner asked for of what went into 0.1.0 after the 12-17 review (#7): the firmware key, the habluetooth pin, `docs/protocol.md` with `scripts/compact_sender.py` and `tests/test_protocol.py`, and the changelog check's `--untagged`. The dongle's side is reviewed in ESPHome for Freematics' `docs/audits.md`. Not the full checklist.

- **Checked and fine:** the proof is compared in constant time (`hmac.compare_digest`) after the request's shape, time window (5 minutes) and order are checked; anything else is refused with 403 *before* whether an install waits is looked at, so a request without the key learns nothing (not even 404); a refusal is logged once until one is taken, never with the key or the request; the key is 128 random bits (`secrets.token_hex(16)`), made at setup for an entry from before, shown only to admins (setup, Reconfigure, the options, as the webhook URL is), redacted from diagnostics, and kept in the entry's data like the webhook ID (so in Home Assistant's backups as that is); a request that isn't base64 gets 400. Tests cover each refusal, the once-only rule, the warning and the migration, at 100% coverage. The protocol doc's example and the reference sender are checked against the decoder byte for byte.
- **Accepted:** the newest request taken is kept in memory, so for 5 minutes after Home Assistant restarts a proof already used could be used again; that needs the request itself, which only travels inside TLS to Home Assistant (or Home Assistant Link). `?H`, the local address, stays without the key: it's Home Assistant's address on the home network and the same webhook ID.
- **Known:** a dongle on ESPHome for Freematics 0.1.0 can't take updates through 0.1.0 (it gets 403) until it runs the 0.1.0 release with its key (re-released 12-21; the first 0.1.0 predates the key).

## 2026-12-17: final review before 0.1.0 (second)

Alongside the dongle's (its `docs/audits.md`), after 12-15 to 12-17's changes (the combined Fault codes sensor, firmware versions from the image, the local address for everything). Every step of this checklist and of `repo-review`:

1. **Pull requests:** none open but the release pull request (#5).
2. **Pins:** taken: ruff 0.17.8 (patch) and mypy 2.5.0 (core's pin now). pytest-homeassistant-custom-component 0.13.375 is still its newest (Home Assistant 2026.10.4, while 2026.12.2 is out and newest). Actions at their latest tags; hassfest's pin unchanged.
3. **Security:** CodeQL 2.27.7 (Python and Actions security-and-quality suites): nothing. The webhook ID and the firmware link's key never logged; the local address answered only to the dongle's `?H` and never logged. Alerts: ask the owner.
4. **Checks:** ruff, mypy, pytest at 100% coverage, the markdown, release and quality-scale checks pass.
5. **The contract with the dongle:** `compact.py` and the dongle's `tests/compact.py` differ only in their docstrings; extra 23 (manufacturer fault codes) is gone from both, and an older dongle that sent it would have it skipped like any extra this reader doesn't know.
6. **Data and load, measured:** the answers are unchanged (an empty 200 or a letter per waiting request; `?H` answers the local address). Kept now as `tests/test_load.py` (skipped unless `COMPACT_GPS_BENCH=1`): 40 records (the most the dongle sends) in 27 ms, 2,000 records (a body near the limit) in 72 ms, posted through the test client and handled.
7. **Quality scale:** all 54 rules covered, Platinum.
8. **Entity model:** the Manufacturer fault codes sensor is out with the dongle's request; the Fault codes sensor gathers stored, pending and permanent codes; every name through `strings.json`, identical to `translations/en.json`.
9. **Upstream:** Home Assistant 2026.12.2 is the newest release; nothing in webhook, cloud, device tracker or event platforms since the last review that this uses.
10. **Docs:** README's setup now explains the local address for everything, and the firmware section the uploaded image's version; the `[Unreleased]` section reads as release notes.
11. **Leftovers:** none. **Refactoring:** `device.py` (848 lines) held the data classes, the device's state, the webhook handling and the requests: the data classes (position, trips, events, vehicle) are now in `state.py`, leaving the device and what changes it (694 lines). Done before the release at the owner's word, no behaviour change. **The test harness:** pytest-homeassistant-custom-component's newest release is still 0.13.375 (PyPI, 2026-10-25, Home Assistant 2026.10.4); forced onto Home Assistant 2026.12.2 it doesn't load (Home Assistant's `httpx2` alias, a logger helper it imports that 2026.12 removed), so the tests can't run on 2026.12 until it releases again; hassfest and the HACS action check against current Home Assistant.
12. **Record it:** this section.

## 2026-12-15: resource budget review

Alongside the dongle's (its `docs/audits.md`), at the owner's question whether the final review covered data and size: the integration's part is what it answers and what it asks of the dongle. The webhook answers with an empty 200, or one letter for each request waiting; nothing it does makes the dongle send more. The dongle's request costs, measured against Home Assistant Link (a resumed TLS handshake 0.7 KB, a new one 4.8 KB, about 1.2 KB of TCP, IP and HTTP headers per batch), are many times a batch's records, so a leaner body format (base85, about 0.35 KB an hour) isn't worth a contract change; what saved bytes was batching under Home Assistant Link's 5-minute idle timeout (the dongle's `ha_send_interval` now 270 s), which the docs here now say. The checklist above has a step for this.

## 2026-12-14: final review before 0.1.0

The whole integration on `dev`, alongside the dongle repository's final review, before the first release. Every step of the `repo-review` checklist, in order:

1. **Pull requests and pins:** none open; only `dev` and `main` on the remote. Taken: ruff 0.17.7. pytest-homeassistant-custom-component 0.13.375 is still its newest (Home Assistant 2026.10.4, while 2026.12.2 is out); mypy 2.4.1 current; the actions at their latest tags (checkout 7.0.1, setup-python 7.1.0, hacs/action 22.5.0); hassfest's `master` has moved, but not in its `hassfest/` folder, so its pin stays. The test requirements' header still said "the Freematics integration": fixed.
2. **Security:** CodeQL 2.27.7 (Python and Actions security-and-quality suites): nothing. The owner's latest diagnostics redact the webhook ID and carry no coordinates; the webhook ID is never logged. Alerts: for the owner to look at.
3. **Correctness:** ruff, mypy, the tests at 100% coverage, the markdown, release and quality scale checks pass.
4. **Tests and tooling:** the decoder is the same as `tests/compact.py` in raetha/esphome-freematics but for the docstring; today's fault code tests use the Subaru's real code (P2404).
5. **Performance:** nothing changed in how a batch is handled since the 12-07 review; a batch is decoded once and handled without blocking.
6. **Quality scale:** all 54 rules covered, tier Platinum; `docs/quality-scale.md` still true of the code.
7. **Entity model and translations:** unchanged since 12-07 but for the fault codes, which now stay until a stop brings new ones or the count is 0 (`f3712c0`, the owner's Subaru showed a count of 1 with no code). **Fixed:** the log upload notification's title and text were English strings in the code: they come from the translations now (the `exceptions` section, the one free text may go in, read in Home Assistant's language). `strings.json` and `translations/en.json` are identical.
8. **Upstream:** Home Assistant 2026.11 and 2026.12: the cloud component is now named Home Assistant Link in its UI, with the same `cloud` domain and the same cloudhook calls (checked in 2026.12.2's source). **Fixed:** the texts, README and docs say Home Assistant Link, with its old name once in the README and in the two texts that ask users to subscribe. Dict-style `DeviceInfo` access is deprecated: not used here. New for the Marketplace: a `connectivity` key in the manifest, categories, and README sections it leaves out. Proposed for after the release (they need a hassfest that knows them).
9. **Docs:** the changelog read as release notes: history phrasing in the fault codes and firmware update lines rewritten, a double blank line removed.
10. **Leftovers:** none found.
11. **Refactoring:** nothing worth doing before the release.
12. **The product as users run it:** the owner's logs and diagnostics of 12-14 showed the fault code gap (fixed) and the local log upload stall (fixed on the dongle).
13. **repo-workflow:** checked against the skill as it is today: default branch `main`, squash only, head branches deleted, `dev` protected (force pushes allowed, deletion not), the `main` ruleset active with `CI passed` and code scanning required, the README's badge row as the skill lists it, FUNDING, CONTRIBUTING, DRAFT and the licence's copyright line present. No differences; no recorded deviations. The session's remote still used the repository's old name: corrected.
14. **Before the release:** `manifest.json` holds 0.1.0; the release branch dates the changelog and deletes `DRAFT`.

## 2026-12-07: full review

The whole integration on `dev`, alongside the dongle repository's review, after the log uploads, the requests from Home Assistant and the vehicle sensors.

- **Pull requests and pins:** none open; only `dev` and `main` on the remote. pytest-homeassistant-custom-component 0.13.375 is still its newest (Home Assistant 2026.10.4; 2026.12.1 is out); ruff 0.17.6 and mypy 2.4.1 current; the actions at their latest tags, pins checked against the tags.
- **Security:** CodeQL 2.27.6 (Python and Actions security-and-quality suites): nothing. Workflows: `contents: read` at the top, write only on release, sync-dev and the test build, `persist-credentials: false` on every checkout but sync-dev's, the gate job needs every check job. The VIN, new tonight, is redacted in diagnostics; the webhook ID still never logged.
- **Correctness:** ruff, mypy, the tests at 100% coverage, the markdown, release and quality scale checks.
- **The contract with the dongle:** `compact.py` and the dongle's `tests/compact.py` differ only in their docstrings (vehicle extras 10 to 16 included).
- **Fixed:** the changelog's `[Unreleased]` link sat in the middle of the section, and a "Changed" entry (48 KB log chunks) contradicted an "Added" one (16 KB bodies): one entry now, as first-release notes, and the log notification's entry no longer tells its history; the guide said the webhook reads at most 8 KB (it's 64 KB, `MAX_BODY`); the README said "two requests" before listing four, and its build badge's text said Validation; the quality scale's comments named no switches (action-exceptions), and missed the VIN (diagnostic), the new device classes and the OBD switches disabled by default.
- **Quality scale:** every rule's status still true of the code with the vehicle entities (made once a dongle sends a value; translated names and icons; problem and battery device classes); Platinum stands.
- **Entity model:** against the developer guidance: the fault codes ride as an attribute of the fault count, which changes with them; the VIN is a diagnostic sensor (the device registry has no field for the car's identity, and the device is the dongle, not the car).
- **Upstream:** Home Assistant's developer blog since 11-30: device info as a dict and the device info constants deprecated in 2026.12 (the integration uses `DeviceInfo` fields and neither), `UNDEFINED` renamed (not used), and a connectivity filter for the Marketplace (its teaser names no manifest field: to look at again once the post's details are public).
- **Translations:** every name through `strings.json`, identical to `translations/en.json`, the new entities and the fault codes' attribute included.
- **repo-workflow:** checked against the skill as updated today: default branch `main`, squash only, head branches deleted, `dev` protected (force pushes allowed, deletion not), the `main` ruleset active. Missing, for the owner to click: the ruleset's **Require status checks** (`CI passed`) and **Require code scanning results** (CodeQL); the API shows only deletion, force-push and pull request rules.
- **Leftovers:** the "Request OBD listen" switch went with the dongle's listening on 12-08 (two listens on the Volvo heard nothing; the owner decided reading is the path): its switch leaves the registry of existing installs, and a stored listen request is dropped.

## 2026-11-30: full review

The whole integration on `dev`, alongside the dongle repository's review. A first pass the same morning reviewed only the dongle repository; this one covers this repository and the steps that pass skipped.

- **Pull requests and pins:** none open but #1 (below). pytest-homeassistant-custom-component 0.13.375 is still its newest (Home Assistant 2026.10.4); ruff 0.17.6 and mypy 2.4.1 current. Home Assistant 2026.11.3 and 2026.12.0b3 are out: the webhook, cloud, network, config entry flow, device tracker, event, binary sensor, sensor and diagnostics code the integration uses keeps the same API (2026.10.4 against 2026.12.0b3); the entity classes moved to `entity.py` modules but are still exported where the integration imports them. The tests can't run under the beta (the harness pins 2026.10.4).
- **Security:** CodeQL 2.27.6 (Python and Actions security-and-quality suites): nothing. Ruleset on `main` active, `dev` protected (force pushes allowed, deletion not), squash only.
- **Correctness:** ruff, mypy, the tests at 100% coverage, the markdown and release checks; CI green on `dev`.
- **Contract with the dongle:** `compact.py` and the dongle repository's `tests/compact.py` differ only in their docstrings.
- **Quality scale (new):** the integration had no assessment, which `repo-workflow` asks of every integration from its first release. Every one of core's current rules is assessed in `quality_scale.yaml`; the rules support Platinum; a CI check from ha-dockhand compares the file with core's rule list and the declared tier with the rules. On pull request #1 (`try/quality-scale`) for the owner to review before the tier is declared, mainly the judgement calls in `docs/quality-scale.md` (entity-unavailable).
- **Fixed on `dev`:** the README's setup pointed to installation instructions "below" that didn't exist: it now has installation (Marketplace and by hand), supported devices, how it updates, known limitations, removal, and how to leave test builds; every platform sets `PARALLEL_UPDATES = 0`; the README links the dongle's example on `main` (the Marketplace shows the README with releases; until both repositories' first releases the link reaches only `main`'s skeleton).
- **repo-workflow:** checked against the current skill: branches and default branch, changelog, tags, CI (permissions, pins, `persist-credentials`, the gate, release, sync-dev, test-build numbering), Dependabot, the files every repo gets, links, licence. Differences found: the quality scale file, tier, badge and check (pull request #1), the README's way back from test builds and its cross-repository link (fixed).
- **Translations:** `strings.json` and `translations/en.json` identical; every entity name, state and flow text goes through them; event attributes are data, not translated.
- **Performance:** nothing is polled; each batch is decoded and applied once, in proportion to its records (at most about 1.4 KB). Nothing to measure beyond that.

## 2026-11-27: full review (before an alpha release)

The whole integration on `dev` (0.1.0, DRAFT), after a week on the owner's dongle in the Volvo.

- **Pull requests and pins:** none open. pytest-homeassistant-custom-component 0.13.375 (Home Assistant 2026.10.4) is its newest release; mypy 2.4.1 is core's; ruff 0.17.5 → 0.17.6 (patch, taken). Actions at their latest tags, pins match; hassfest's folder hasn't changed since its pin.
- **Security:** CodeQL 2.27.6 (Python and Actions security-and-quality suites): one unused import in a test (removed), nothing else. Workflows: `contents: read` at the top, `persist-credentials: false` on every checkout that doesn't push, actions pinned to commit SHAs, one `CI passed` gate. The webhook ID appears in no log; diagnostics redact it.
- **Correctness:** ruff, mypy, 64 tests at 100% coverage, the markdown and release checks pass. `compact.py` matches the dongle repo's copy except for its docstring.
- **Upstream:** Home Assistant 2026.12.0b2 can't run the tests yet: the test harness pins 2026.10.4 and fails to import under the beta (an `httpx` alias clash in the harness, not this code). The only warnings in the suite come from Home Assistant's own `http` component.
- **Fixed:** the README said batches go every 2 minutes (the dongle's default is 5, `ha_send_interval`); the lint settings ignored unused imports and import order in the tests with a reason copied from another project, and listed ignores for rules never selected (now just the rules used; two import orders fixed); a trip restored from storage without its end time was handled for test builds from before 2026-11-23 (removed with its test: no compatibility before the first release).
- **Checked and fine:** entities follow Home Assistant's model (values that change on their own are entities, diagnostics categorised, names from translations, the tracker named after the device); `strings.json` and `translations/en.json` are identical; the quality scale isn't tracked (no `quality_scale.yaml`), which a HACS integration doesn't need.
