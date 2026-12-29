<!-- ha-marketplace:exclude-start -->

[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-orange.svg?style=for-the-badge)](https://hacs.xyz/docs/faq/custom_repositories/) [![Release](https://img.shields.io/github/v/release/raetha/ha-compact-gps-tracker?style=for-the-badge)](https://github.com/raetha/ha-compact-gps-tracker/releases) [![Build](https://img.shields.io/github/actions/workflow/status/raetha/ha-compact-gps-tracker/build.yml?branch=main&label=build&style=for-the-badge)](https://github.com/raetha/ha-compact-gps-tracker/actions/workflows/build.yml) [![Quality Scale](https://img.shields.io/badge/dynamic/json?style=for-the-badge&color=41BDF5&logo=home-assistant&label=quality%20scale&url=https://raw.githubusercontent.com/raetha/ha-compact-gps-tracker/main/custom_components/compact_gps_tracker/manifest.json&query=$.quality_scale)](https://github.com/raetha/ha-compact-gps-tracker/blob/main/custom_components/compact_gps_tracker/quality_scale.yaml) [![Installs](https://img.shields.io/badge/dynamic/json?style=for-the-badge&color=blue&label=installs&cacheSeconds=3600&url=https://analytics.home-assistant.io/custom_integrations.json&query=$.compact_gps_tracker.total)](https://analytics.home-assistant.io/custom_integrations.json) [![Downloads](https://img.shields.io/github/downloads/raetha/ha-compact-gps-tracker/total?style=for-the-badge)](https://github.com/raetha/ha-compact-gps-tracker/releases)

<!-- ha-marketplace:exclude-end -->

# Compact GPS Tracker for Home Assistant

A Home Assistant integration for GPS trackers that report in a compact, low-data format through a webhook: built for Freematics ONE+ OBD dongles running [ESPHome for Freematics](https://github.com/raetha/esphome-freematics), and open to any device with a GPS and a network connection that sends the same batches (its `compact_gps_uplink` component, or your own sender: [docs/protocol.md](docs/protocol.md)). Each tracker (called the dongle below) posts compact batches of its positions and trips to a Home Assistant webhook, and the integration turns them into:

- a device tracker, with an accuracy estimated from the satellite fix;
- speed, heading, altitude, battery voltage and temperature sensors, and satellites, HDOP, cellular signal, cellular data and last report as diagnostics;
- a moving sensor, on from a trip's start to its stop; a live tracking sensor, connected while a trip's batches keep arriving (off when parked, and when a trip's reports stop: out of coverage or unplugged); and a next-report-due time: the dongle is overdue once it has passed with no newer last report (awake, it reports at least every 15 minutes; before sleeping it says when it will report next), for an automation that warns of a dongle gone quiet;
- the dongle's model, firmware version and MAC address on its device, as the dongle reports them once per boot (the MAC address links it with the dongle's ESPHome device, if that one is added too);
- a trip event entity (trip started, trip stopped) to automate on, the stop carrying the trip's distance, duration, top and average speed, which also show as last-trip sensors (a trip whose stop never arrives, because the dongle restarted on the way, ends at its last point with `stop_missed: true`);
- requests for a dongle that can't be reached (asleep, or behind its carrier): each waits in Home Assistant for the dongle's next batch, which comes at the latest with its next heartbeat (every 6 hours while it sleeps), and turning it off before then withdraws it:
  - Request stay awake (timed) turns on the dongle's own "Stay awake for 30min" switch, for an update from Device Builder on Wi-Fi: it stays awake for that long (the dongle's `standby_stay_awake`), not until turned off. The request turns itself off once sent; a dongle that gets it on cellular keeps it, through sleep too, and stays awake once it's on Wi-Fi (needs the dongle's standby package);
  - Request log upload has the dongle send its SD card log over Wi-Fi only (never cellular), staying awake until it's sent (needs its `sd-logs-upload.yaml`). The request stays on, and goes with every answer, until the log has arrived, so a dongle that gets it on cellular sends the log once it's on Wi-Fi, even after sleeping or restarting; it sends at most the last 2 MB of each of its two files. At home it goes to Home Assistant's local address (see [Setup](#setup)). An upload cut short (the dongle lost Wi-Fi and went to sleep) goes on where it was at its next wake on Wi-Fi, so a large log may take several wakes but doesn't keep the dongle awake for long (at most 2 minutes after Wi-Fi drops; after six failed chunks in a row, or 20 minutes of uploading, the dongle rests the upload until its next wake, or 30 minutes if it's still awake). Home Assistant keeps the two files for a day in its config folder (`compact_gps_tracker/<entry ID>/`, one folder per dongle), links them in a notification for downloading behind Home Assistant's login, then deletes them (or as soon as you dismiss the notification); the request turns itself off when the log has arrived.
  - Request log clear has the dongle delete its SD card log (needs its `sd-logs.yaml`). Request restart has it restart. Both go with the next answer and turn themselves off.
  - Asked together, the requests go in this order: stay awake at once; the log upload; the log clear, once the log has arrived; a waiting firmware update, once no upload is asked or under way (it restarts the dongle); the restart, last (with the clear, two seconds after it).
- the car's own values, from a dongle with ESPHome for Freematics' optional `obd-read.yaml`: fuel level, high-voltage battery (a hybrid's or an EV's, when the car reports it), odometer, outside temperature, Fault codes (every code from all the lists below, once each: the one sensor to watch in an automation), the standard OBD fault codes, stored, pending and permanent (OBD fault codes, OBD pending fault codes and OBD permanent fault codes: what any scan tool reads from the modules the regulations require to answer; each a count, with the codes as an attribute; pending ones are an early warning, not yet confirmed: the dongle reads them once a trip, and a car lists a code as pending only on a drive where its check failed again, so a stored code is often not pending too; permanent ones, also read once a trip, stay after the codes are cleared with a scan tool until the car itself has seen the fault gone) and a check engine problem sensor, each as of the latest trip's stop that read it, and the VIN as a diagnostic; they appear with the first batch that carries one, so a dongle without the package has none;
- firmware updates, for a dongle with ESPHome for Freematics' optional `uplink-ha-firmware.yaml` (see [Firmware updates](#firmware-updates));
- an impact event entity, for dongles with ESPHome for Freematics' optional crash detection: an `impact` event when the dongle detects a crash during a trip (a change of speed of 8 km/h or more within 150 ms, the trigger of cars' own crash recorders), with its change of speed (`delta_v_kmh`), peak acceleration (`peak_g`) and where it happened, and a `rollover` event when it tilts past 60 degrees. An automation can tell the family. It is not an emergency call system: it calls no one and can miss a crash or report one that wasn't (see [the dongle's crash detection page](https://github.com/raetha/esphome-freematics/blob/main/docs/crash-detection.md)). Older firmware sends `peak_g` alone, for any jolt beyond 4 g.

No Traccar server is needed, and it uses little cellular data: a record is about 11 bytes (15 as the base64 text that goes over the air), sent in batches every 4½ minutes (the dongle's `ha_send_interval`) and at once when a trip starts or stops. Home Assistant can't store back-dated positions, so records sent late (after a coverage gap) update the device to the newest one without a track history; for drive history and replay, run Traccar as well (the dongle can report to both).

What it's for: seeing where each car is and whether it's on the road, being told when a trip starts or stops or the car takes a hard knock, keeping a log of trips (distance, time, speeds), and noticing when a dongle has gone quiet.

## Supported devices

Freematics ONE+ dongles (tested on the Model B) running [ESPHome for Freematics](https://github.com/raetha/esphome-freematics) with its Home Assistant webhook uplink (`packages/uplink-ha-webhook.yaml`, the `compact_gps_uplink` component). Other hardware can use that component (any ESP32 with a GPS and a network), or send the compact batches itself: [docs/protocol.md](docs/protocol.md) describes the format, the webhook and its answers, with a worked example, and [scripts/compact_sender.py](scripts/compact_sender.py) is a short reference sender in Python, also a way to try the integration without a device. The stock Freematics firmware and other trackers aren't supported: they don't send this integration's batches.

<!-- ha-marketplace:exclude-start -->

## Installation

Through Home Assistant's Marketplace (HACS on Home Assistant 2026.10 and older): add this repository as a custom repository of type Integration, install Compact GPS Tracker, and restart Home Assistant.

By hand: download `compact_gps_tracker.zip` from the newest [release](https://github.com/raetha/ha-compact-gps-tracker/releases), unpack it into `config/custom_components/compact_gps_tracker/` (the files sit at the zip's top level), and restart Home Assistant.

<!-- ha-marketplace:exclude-end -->

## Setup

1. Install the integration (above) and restart Home Assistant.
2. Settings → Devices & services → Add integration → Compact GPS Tracker, and name the dongle after its car. Home Assistant makes a webhook for it and shows its address: Home Assistant Link's when you subscribe, otherwise your Home Assistant's external HTTPS address (Settings → System → Network). The dongle reaches it from the internet, so nothing else at home needs opening. Reconfigure shows the address again.
3. In ESPHome Device Builder, add the address to Secrets under a name of its own for each dongle (such as `volvo_webhook_url`), set the device config's `ha_webhook_url: !secret volvo_webhook_url`, and install the dongle with [`examples/ha-integration.yaml`](https://github.com/raetha/esphome-freematics/blob/main/examples/ha-integration.yaml), or [`examples/tracking-server-and-ha.yaml`](https://github.com/raetha/esphome-freematics/blob/main/examples/tracking-server-and-ha.yaml) if it also reports to a tracking server such as Traccar.

The address is the dongle's only key: keep it private.

**At home, the local address:** on Wi-Fi the dongle asks the integration once for Home Assistant's local address, checks at each Wi-Fi connection whether it answers there, and if it does sends everything there (batches, requests, log uploads and firmware downloads), so nothing at home depends on Home Assistant Link (Home Assistant Cloud before Home Assistant 2026.12)'s relay. It's Home Assistant's "Local network" URL (Settings → System → Network), or the address Home Assistant works out for itself when that's not set. An `https` address needs a certificate the dongle can check (a public one, such as Let's Encrypt's, behind a reverse proxy); plain `http` works too. On other networks, on cellular, or when the local address doesn't answer, everything goes through the webhook address above. Neither the integration nor the dongle logs the local address.

For a street address like Traccar's, add the [places](https://github.com/custom-components/places) integration (from HACS) with the dongle's device tracker: it looks positions up in OpenStreetMap, with no key. Home Assistant has no address lookup of its own.

## Example: a dongle that stopped reporting

Next report due is when a quiet dongle should have reported again: 45 minutes after an awake dongle's last report, or a little after the time a sleeping one said it would wake. Each report moves it later, so an automation that fires at that time only fires when the dongle missed it: unplugged, out of coverage for a long while, or broken. Replace `volvo` with the dongle's name and the notify action with yours:

```yaml
alias: Volvo's tracker stopped reporting
triggers:
  - trigger: time
    at: sensor.volvo_next_report_due
conditions:
  # Fires only if no report moved the time on in the meantime.
  - condition: template
    value_template: "{{ now() >= states('sensor.volvo_next_report_due') | as_datetime }}"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: Volvo tracker
      message: >-
        No report since
        {{ as_timestamp(states('sensor.volvo_last_report')) | timestamp_custom('%-I:%M %p on %b %-d') }}.
mode: single
```

A car out of coverage for a long drive fires it too; the dongle keeps what it records and sends it all once back in coverage.

## How it updates

Nothing is polled: the dongle sends a batch every 4½ minutes on a trip (its `ha_send_interval`), at once when a trip starts or stops, one record every 15 minutes while parked and awake (`ha_heartbeat_interval`), and one before it sleeps saying when it will report next. Each batch moves every entity to the newest record in it. The answer to a batch is empty unless a request waits: a letter each.

## Firmware updates

A dongle with ESPHome for Freematics' `uplink-ha-firmware.yaml` (installed once with Device Builder) reports the firmware image it runs, and gets a Firmware update entity. To update it, or roll it back:

Once, before the first update: in the integration, the dongle's Configure shows its **firmware key**. In ESPHome Device Builder, add it to Secrets under a name of its own (such as `volvo_firmware_key`), set the device config's `ha_firmware_key: !secret volvo_firmware_key`, and install once from Device Builder. The dongle proves it has the key before it gets an image, so the webhook URL alone never does.

1. In ESPHome Device Builder, the dongle's menu → Download → "OTA format" (a `.bin` file).
2. Settings → Devices & services → Compact GPS Tracker → the dongle's Configure: upload the image. The update entity shows it as the latest version, in the form the installed version takes (`0.1.0+b7f80d2 (882117c1)`: the version and the commit it was built from, then the image's ID); an image that doesn't carry its version shows when it was built instead. Any image other than the running one counts, so an older one rolls back.
3. Install it from the update entity. The request waits for the dongle's next batch; the dongle downloads the image once it's parked, with enough memory and its car battery not low, and restarts into it (one that doesn't start properly rolls back by itself). The entity shows the install in progress until the dongle reports running the image. Removing the image in the options withdraws an install that's waiting.

The dongle downloads from Home Assistant's external HTTPS address (Settings → System → Network, or Home Assistant Link's remote access), or at home from its local address, at a link with a random key that only the dongle gets, once it's ready to download and has proved it has its firmware key. Home Assistant Link's webhook relay can't carry the download.

**Security:** an ESPHome image holds what went into its build: the Wi-Fi password, the API and OTA keys, the webhook URL. So getting one takes two keys: the link is given only to a request posted to the dongle's webhook that proves it has the firmware key (each proof works once, within 5 minutes of Home Assistant's clock, and the key itself never travels), and the link's own random key opens the image only until the dongle runs it (or the image is removed). Someone who learned the webhook URL could post fake positions, but not fetch the image. Keep both in ESPHome's secrets and out of anything you share; the integration never logs them, and diagnostics redact them.

**Cellular data:** an image is about 1.2 MB, which Home Assistant serves deflated (about 0.8 MB to download), and a download cut short starts over. By default the dongle waits for Wi-Fi, any network it knows; Allow updates over cellular in the options lets it download over cellular too, with a usable signal, which on a pay-as-you-go SIM costs more than weeks of tracking.

## Known limitations

- Home Assistant can't store back-dated states: records that arrive late (after a coverage gap) move the device to the newest one, without the track in between in the history. Trip starts and stops still fire, carrying the time they were recorded. For drive history and replay, run Traccar as well.
- Between batches the position is up to 4½ minutes old on a trip; a shorter `ha_send_interval` costs cellular data.
- The dongle needs an HTTPS address it can reach from the internet: Home Assistant Link's, or Home Assistant's own external HTTPS URL.
- Entities keep their last values while a dongle is quiet (a parked car is where it was): Live tracking and Next report due say whether it's still reporting. Asleep, a dongle still reports with each standby heartbeat (every 6 hours by default), so a day past its Next report due its values go unavailable until it reports again, all but the location (where it last was stays on the map, however long ago) and Last report, Next report due and Live tracking.

## Troubleshooting

Diagnostics (the device's ⋮ menu → Download diagnostics) are safe to post: they count the batches and records received, those missed or sent twice, and how late the newest one arrived, with the webhook ID redacted, no coordinates and no firmware image link. For more, turn on debug logging (Settings → Devices & services → Compact GPS Tracker → ⋮ → Enable debug logging): each batch and every record in it is logged, coordinates included, so check a debug log before posting it.

## Removal

Settings → Devices & services → Compact GPS Tracker → the dongle's ⋮ menu → Delete: this removes its device and entities, its webhook (and Home Assistant Link's address for it) and what it stored, including an uploaded firmware image. Then take `ha_webhook_url` and the webhook uplink out of the dongle's ESPHome config, or it keeps posting to an address that no longer answers. To remove the integration itself, delete every dongle, then remove Compact GPS Tracker in the Marketplace (or delete `config/custom_components/compact_gps_tracker/`) and restart Home Assistant.

## Test builds

Add this repository to Home Assistant's Marketplace (HACS on Home Assistant 2026.10 and older) as a custom repository of type Integration, turn on pre-releases for Compact GPS Tracker (its ⋮ menu, or its **Pre-release** switch), and install the newest test build. To go back, turn pre-releases off and use Redownload to pick the newest release.
