# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

First release: Compact GPS Tracker, for GPS trackers reporting in a compact format through a webhook, built for Freematics ONE+ dongles running ESPHome for Freematics (named Freematics until this release was ready; its domain is `compact_gps_tracker`).

### Added

- A Cellular data sensor (diagnostic): the dongle's cellular data since it was powered on, as it counts it (ESPHome for Freematics from this version, once a batch, 5 bytes). It only goes up, so Home Assistant's statistics give the use per day and month, and a Utility Meter helper on it gives a monthly total that resets on the SIM's billing day, with last month's beside it.
- A dongle can ask for the webhook at Home Assistant's local address, to send log uploads there on Wi-Fi instead of through Home Assistant Link's relay (ESPHome for Freematics from this version); the address is never logged.
- Request log clear and Request restart switches: the dongle clears its SD card log, or restarts, when its next batch gets the answer, wherever it is (ESPHome for Freematics' firmware from this version). Asked with a log upload, they wait until the log has arrived (README: the order of requests).
- Firmware updates, for dongles with ESPHome for Freematics' firmware update package: upload an image (Device Builder's "OTA format" download) in the options and install it from the dongle's Firmware update entity, which appears once the dongle reports the image it runs. An older image rolls back. The dongle downloads it from Home Assistant's external HTTPS address once it's parked, over Wi-Fi only unless the options allow cellular; Home Assistant serves it deflated, about 0.8 MB of a 1.2 MB image each try (ESPHome for Freematics' firmware from this version); the link, with a random key, goes only to the dongle and only when it's ready to download.
- The car's own values, for dongles with ESPHome for Freematics' OBD package: fuel level, high-voltage battery (a hybrid's or an EV's, when the car reports it), odometer, stored and pending fault codes (each a count, with the codes as an attribute), a check engine problem sensor and the VIN (diagnostic), each as of the newest trip's stop that read it. They appear with the first batch that carries one, so dongles without the package get none; diagnostics redact the VIN.
- The device's serial number: the 8-character ID Freematics' own firmware shows and reports for the dongle, worked out from the MAC address the dongle already sends (the dongle has no serial number of its own).
- Each dongle is added with a name and gets its own webhook: Home Assistant Link's address when you subscribe, otherwise Home Assistant's external HTTPS address; Reconfigure shows it again.
- Requests for a dongle that can't be reached: each waits for the dongle's next batch, even while it sleeps, and goes in the answer (a byte each). Request stay awake (timed) turns on the dongle's own timed Stay awake switch (30 minutes by default) once the dongle is on Wi-Fi, and turns itself off once sent. Request log upload has the dongle send its SD card log over Wi-Fi (asked on cellular, it waits for Wi-Fi; at most the last 2 MB of each file); Home Assistant keeps it for a day in its own folder per dongle, links it in a notification for download behind its login, then deletes it.
- The log notification's links download the files, opening in a new tab; it says when the log arrived, and dismissing it deletes the files, so it never comes back after Home Assistant restarts (it's posted again after a restart only while the log is still kept).
- The webhook takes bodies up to 64 KB (log chunks up to 48 KB, which the dongle streams from its card: few round trips through Home Assistant Link), whole whether they arrive in pieces or through Home Assistant Link.
- A log upload goes on where it was after the dongle slept or lost Wi-Fi, or when a chunk arrived after the dongle had given up on it and sent it again smaller, rather than starting over (while Home Assistant hasn't restarted).
- Diagnostics show the requests waiting and how log uploads went (chunks, bytes, sizes, refusals and why), and a refused chunk is logged as a warning.
- A device tracker per dongle, with an accuracy estimated from the fix's HDOP, and speed, heading, altitude, battery voltage, satellites, HDOP and last report sensors.
- A moving sensor (on from a trip's start to its stop) and a trip event entity (trip started, trip stopped, with the time the dongle recorded it), so late reports still fire.
- Each trip added up when it stops: distance, duration, top and average speed (distance and top speed from the dongle, counted from every GPS fix, when it sends them with the stop, so they're right even when it sends Home Assistant only trips' starts and stops; otherwise from the points received), on the trip-stopped event and as last-trip sensors (kept across restarts, including a trip under way). A trip whose stop never arrives (the dongle restarted on the way, for one) ends at its last record when the dongle next reports parked or starts another trip; its trip-stopped event says so with `stop_missed: true`.
- An impact event entity, fired when the dongle reports a crash, with its peak (in g), its change of speed (`delta_v_kmh`, from ESPHome for Freematics' crash detection) and position, or a rollover (event type `rollover`); and temperature and cellular signal sensors from the values the dongle sends with trip starts, stops and heartbeats.
- A live tracking sensor (connectivity, diagnostic), connected while a trip streams: on a trip, with a batch at least every 10 minutes (the dongle sends one every 5). A next report due sensor (a time): 45 minutes after an awake dongle's last report, or 15 minutes past the time it said, before sleeping, it would report again; once it has passed with no newer last report, the dongle is overdue (out of coverage, unplugged or broken). Neither costs the dongle anything. The README has an example automation for a dongle that stopped reporting.
- A trip's start is dated when the car started moving, which the dongle can only work out once its GPS has a fix: a start older than records already shown is still taken (once), and a start sent without a position begins at where the car was parked.
- A trip that ended while the dongle had no power (the car parked, then the dongle unplugged or the power cut) gets its real stop, which the dongle reports once powered again, dated at the trip's last fix at moving speed, even though that's older than the slow fixes it sent while parking.
- The dongle's model (ONE+ Model B), firmware version and MAC address on its device, as it reports them once per boot; ONE+ until it does. The MAC address links the device with the dongle's ESPHome device, when that one is in Home Assistant too (linked devices, Home Assistant 2026.10 and later); diagnostics show it redacted.
- A dongle's entities go unavailable a day past its next report due (unplugged, broken or out of coverage that long), apart from its location (where it last was stays on the map, however long ago) and Last report, Next report due and Live tracking, and come back with its next report; both are logged once.
- Batches are compact (about 11 bytes a record, with extras in tagged fields that older versions skip, sent as base64 text so they pass through Home Assistant Link) and answered with an empty 200 unless a request waits (a letter each), keeping the dongle's cellular data low; a batch sent again because its answer was lost is taken once.
- The last state survives restarts. Diagnostics are safe to post (the webhook ID is redacted and no coordinates are included) and show the batches and records received, batches missed, repeats, and how late the newest batch arrived; debug logging logs every batch and record.
- The stored fault codes stay until a trip's stop brings new ones or the fault count drops to 0: a trip's start and a heartbeat carry the count without the codes.

### Internal

- A backlog of its own (`docs/backlog.md`) for ideas set aside, moved from ESPHome for Freematics' backlog.
- A firmware update counts as installed when the dongle's running image matches the uploaded one on the 8 hex digits it reports, checked again when the entry loads; an image's label falls back to ESPHome's build time, as ESPHome's images carry none of their own.
- The README says why a stored fault code is often not pending too.
- The README's setup points at the dongle's example configs for Home Assistant's integration alone (`examples/ha-integration.yaml`) or beside a tracking server (`examples/tracking-server-and-ha.yaml`).
- The quality scale check reads Home Assistant's rule list through GitHub's API with the workflow's token in CI (the raw file is rate-limited on shared runners) and retries a rate limit or outage twice, as ha-dockhand's does.
- The README suggests the places integration for street addresses.
- The README covers installation (from the Marketplace or by hand), supported devices, how entities update, known limitations, removal, and how to leave test builds.
- The README opens with the same badges as the owner's other integrations: Marketplace, release, build, quality scale and installs.
- Every platform sets `PARALLEL_UPDATES = 0`: nothing is polled or sent.
- The README links to the dongle's example config on its `main` branch, as the Marketplace shows it with releases.
- The integration declares its Home Assistant quality scale tier (Platinum) from an assessment of every rule (`quality_scale.yaml`, `docs/quality-scale.md`), shown by a README badge; CI checks the file against Home Assistant's current rule list and the declared tier against the rules.
- The license names the copyright holder as Elias Hunt (raetha).
- A review checklist and log (`docs/audits.md`).
- The docs give the dongle's new default batch interval, 4½ minutes, under the 5 minutes Home Assistant Link keeps an idle connection.
- The Marketplace (Home Assistant 2026.12 and later) files the integration under Presence & location → Trackers and Vehicles & transport → Cars & EVs, with Cloud as how it connects, and leaves the README's badges and manual installation out of its page.
- The log upload notification's text goes through the integration's translations, like every other text it shows.
- Home Assistant Cloud is called Home Assistant Link, its name from Home Assistant 2026.12, in the integration's texts and docs.
- Lint settings trimmed to the rules the project uses (unused imports and import order are checked in the tests too); ruff 0.17.6.

[Unreleased]: https://github.com/raetha/ha-compact-gps-tracker/commits/dev
