# Quality scale

The integration meets every rule of Home Assistant's [integration quality scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/) up to and including Platinum. `custom_components/compact_gps_tracker/quality_scale.yaml` records each rule's status (`done`, `exempt` or `todo`) and how it's met or why it doesn't apply. The tier is our own assessment: Home Assistant reviews only core integrations.

## What's checked automatically

| Check | Where | Catches |
|---|---|---|
| `scripts/check_quality_scale.py` | CI (`quality-scale` job) | A rule Home Assistant added or retired that `quality_scale.yaml` doesn't match; an unknown status; a `todo` or `exempt` rule with no reason given; a `quality_scale` tier in `manifest.json` other than the highest one the rules support |
| `mypy` with `mypy.ini` (Home Assistant core's strict settings) | CI (`tests` job) | **strict-typing** |
| `pytest --cov-fail-under=100` | CI (`tests` job) | Any line no test runs (**test-coverage** asks for 95%) |
| hassfest | CI | The manifest (including the declared tier) and translations |

The script fetches the rule list from Home Assistant core's `dev` branch (`script/hassfest/quality_scale.py`, the list hassfest uses), so a new rule can fail CI on a commit that changed nothing here: that's the signal to read the new rule and add it. A rule going back to `todo` fails the check until `manifest.json`'s tier is lowered in the same change; the README's badge reads the tier from `main`, so it shows the released one.

## Review

Part of every full review (`docs/audits.md`). The automated checks don't judge whether a rule marked `done` still is, so:

1. Read what changed in the rules since the last review: the history of `docs/core/integration-quality-scale/` in [home-assistant/developers.home-assistant](https://github.com/home-assistant/developers.home-assistant) and the developer blog's quality scale posts. A rule's requirements can change without its name changing.
2. For anything added since (an entity, an option, a repair issue), go through the rules it touches: a new entity needs **entity-translations**, **icon-translations**, **entity-category**, **entity-device-class** and **entity-disabled-by-default** checked.
3. Re-read the comments the changes made stale: they say how each rule is met, so they drift with the code. Name what's covered rather than counting it.

## Rules where the reasoning isn't obvious

- **entity-unavailable**, **log-when-unavailable**: a dongle is quiet whenever the car is parked and it sleeps, and its last values stay true then (a parked car is where it was), so a quiet dongle doesn't make them unavailable. Asleep it still reports with each standby heartbeat (every 6 hours by default), so a day past its Next report due it's unplugged, broken or out of coverage for that long: then its values go unavailable, with a line in the log, and come back with its next report. Last report, Next report due and Live tracking stay available, since they're about the reporting itself, and so does the tracker, the owner's call (2026-11-30): where a dongle last was can matter months later (a tracker found and unplugged at a seasonal property), and with the recorder's default 10-day purge the tracker's state is the only lasting copy. Home Assistant's rule would have the tracker go unavailable too; this is the one place the integration departs from it. The day is `UNAVAILABLE_AFTER` in `const.py`.
- **unique-config-entry**: exempt. An entry is made before the dongle knows its address, so there's nothing to recognise a second entry for the same dongle by.
- **test-before-configure**, **test-before-setup**: exempt. The dongle posts to Home Assistant; there's nothing to connect to. The flow does check that Home Assistant has an HTTPS address the dongle can reach.
