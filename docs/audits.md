# Audits

Quality, security and housekeeping reviews. Repeat when the owner asks for a full review, and before every release; record each one below, newest first.

## Checklist for a full review

1. **Open pull requests**, Dependabot's especially (`gh api "repos/raetha/ha-freematics/pulls?state=open"`; sessions have the REST API, not GraphQL): read each diff, check its CI, check action pins against their tags (`git ls-remote https://github.com/<owner>/<action> refs/tags/<tag>`).
2. **Pins:** pytest-homeassistant-custom-component (its newest release pins the Home Assistant version the tests run), ruff, mypy (the release Home Assistant core pins), the actions; hassfest's `master` pin moves only when its `hassfest/` folder changed. Check PyPI directly (`https://pypi.org/pypi/<package>/json`): `pip index` on the system Python hides releases that need Python 3.14.
3. **Security:** sessions can't read code scanning, Dependabot or secret scanning alerts: ask the owner. Run CodeQL locally (the `python-security-and-quality` and `actions-security-and-quality` suites) over a copy of the tracked files. The webhook ID never reaches a log, diagnostics redact it and carry no coordinates, and the webhook answers with an empty 200.
4. **Checks:** everything in `CLAUDE.md` → "Validate", with 100% coverage.
5. **The contract with the dongle:** `compact.py` here and `tests/compact.py` in raetha/esphome-freematics differ only in their docstrings.
6. **Quality scale:** `python3 scripts/check_quality_scale.py`, then the review in `docs/quality-scale.md`.
7. **Entity model:** against Home Assistant's current developer guidance (state and attributes, naming, categories); every name through `strings.json`, identical to `translations/en.json`.
8. **Upstream:** Home Assistant releases since the last review (webhook, cloud, device_tracker, event platform changes), and the tests against the newest beta where the test harness allows it.
9. **Docs:** README and `docs/development.md` match the code (intervals, entity names, the automation example); the `[Unreleased]` section reads as release notes.
10. **Leftovers:** compatibility kept for test builds before the first release, settings for rules nobody selected, comments that tell history.
11. **Record it:** a dated section below, and changelog lines for anything users notice.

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
