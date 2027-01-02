# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed

- A batch that was taken is answered with `202` instead of `200`, which is also what Home Assistant says for a webhook it doesn't know. Every version of ESPHome for Freematics takes either. A sender of your own that accepts only `200` has to accept `202` too ([the protocol](https://github.com/raetha/ha-compact-gps-tracker/blob/main/docs/protocol.md)).

### Fixed

- Reports sent while Home Assistant was starting, before the integration had loaded, were lost: Home Assistant answered as if they had been taken. With ESPHome for Freematics 0.2.0 or later, the dongle now keeps them and sends them again. Nothing to set up, and no extra cellular data.

### Internal

- After a release, `dev` is reset only if nobody pushed to it in the meantime.

## [0.2.1] - 2026-12-31

### Fixed

- Live tracking could stay on for good when a dongle went quiet mid-trip right after sending some records a second time (it had missed Home Assistant's answer). It turns off after ten quiet minutes again.
- A record with a date far in the future (a wrong clock) made everything after it look old, so the car seemed to stop reporting. Records dated more than a day ahead are skipped now, with a line in the log.
- An uploaded log could hold a piece twice when the dongle sent it again while Home Assistant was still writing it.

### Internal

- A full review of the integration, recorded in `docs/audits.md`; the development guide covers branches, releases, CI and testing in full.
- The tests run with Home Assistant's own `pytest-homeassistant` package, on Home Assistant 2026.12 (2026.10 until now).

## [0.2.0] - 2026-12-29

### Added

- An Outside temperature sensor, from the car's own reading at the end of each trip, for dongles that read the car's values (ESPHome for Freematics 0.2.0 or later) in cars that report it.

### Fixed

- Uploading a firmware image no longer holds up Home Assistant while the image is checked and compressed (a large image on slower hardware could freeze it for a second or more), and neither does the last step of a log upload.

### Internal

- The release script reads the changelog's compare link again, and Dependabot waits with habluetooth 10 until Home Assistant's test harness works with it.
- The development guide, the contributing page and the quality scale's comments brought up to date with the code.
- README: a Downloads badge (the release zip's downloads), after Installs.

## [0.1.0] - 2026-12-20

First release of Compact GPS Tracker: a Home Assistant integration for GPS trackers that report in a compact format through a webhook, made for Freematics ONE+ OBD-II dongles running [ESPHome for Freematics](https://github.com/raetha/esphome-freematics). Each car's dongle posts small batches of records over cellular or Wi-Fi, through Home Assistant Link or your own HTTPS address; the integration turns them into a tracker on the map, trips, and sensors, with nothing polled.

Install it from the Marketplace, add a dongle by name, and give the webhook address it shows to the dongle's configuration (the [README](https://github.com/raetha/ha-compact-gps-tracker/blob/main/README.md) walks through it).

### Added

- **Where the car is:** a device tracker per dongle, with an accuracy from the GPS fix, and speed, heading, altitude, battery voltage and temperature sensors.
- **Trips:** a moving sensor and a trip event (started, stopped) dated when the car really started and stopped, so a late report still fires them, and the last trip's distance, duration, top and average speed.
- **Is it reporting:** Last report and Next report due sensors, and Live tracking while a trip streams. A parked, sleeping dongle stays where it was; a dongle quiet for a day past its next report due goes unavailable, all but its location.
- **Requests while it sleeps:** switches to ask the dongle to stay awake, upload its SD card log, clear its log or restart. Each waits for the dongle's next report and goes back in the answer; an uploaded log is linked in a notification for a day.
- **Firmware updates:** upload an image in the options and install it from the dongle's Firmware update entity; the dongle downloads it once it's parked, over Wi-Fi unless you allow cellular, and an image that doesn't start rolls back. The uploaded image shows with the same version and commit the dongle will report. Each dongle has a firmware key, shown in the options, which its ESPHome build holds: the dongle proves it has it before it gets the image (which holds your Wi-Fi password and other secrets), so the webhook address alone never does.
- **The car's own values,** for dongles with the OBD package: fuel level, odometer, a hybrid's or an EV's battery, the check engine light, stored, pending and permanent fault codes, one Fault codes sensor that gathers them all for automations, and the VIN.
- **Crashes:** an impact event with the peak force, the change of speed and where it happened, and a rollover event, for dongles with crash detection.
- **Cellular data:** a sensor with the dongle's cellular data so far, for a daily or monthly total with Home Assistant's statistics or a Utility Meter helper; cellular signal, satellites and HDOP as diagnostics.
- **At home, Home Assistant's local address:** the integration gives the dongle Home Assistant's local address, and on a Wi-Fi connection where that answers the dongle sends everything there (reports, log uploads, firmware downloads), through Home Assistant Link elsewhere. The address is never logged.
- **Safe diagnostics:** the webhook address and firmware key are never logged, and diagnostics leave out coordinates and the VIN.
- **For anyone building their own tracker:** [docs/protocol.md](https://github.com/raetha/ha-compact-gps-tracker/blob/main/docs/protocol.md) describes the compact batches, the webhook and its answers, with a worked example, and [scripts/compact_sender.py](https://github.com/raetha/ha-compact-gps-tracker/blob/main/scripts/compact_sender.py) is a reference sender in Python.

### Internal

- Checks on ruff 0.17.8 and mypy 2.5.0; a load measurement for reviews (`tests/test_load.py`).
- The values kept for each dongle (position, trips, events, vehicle) in a module of their own (`state.py`); no change in behaviour.
- Saved values from an earlier version load without the ones this version no longer has (a test build's Manufacturer fault codes stopped setup).
- Tests pin habluetooth 9.0.0 until Home Assistant's test harness works with 10.x, and the hassfest check runs on Home Assistant's latest actions.
- The changelog check leaves a version's notes open while it's on `main` without a tag (its release didn't publish).

[Unreleased]: https://github.com/raetha/ha-compact-gps-tracker/compare/0.2.1...dev
[0.2.1]: https://github.com/raetha/ha-compact-gps-tracker/compare/0.2.0...0.2.1
[0.2.0]: https://github.com/raetha/ha-compact-gps-tracker/compare/0.1.0...0.2.0
[0.1.0]: https://github.com/raetha/ha-compact-gps-tracker/releases/tag/0.1.0
