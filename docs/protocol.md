# The compact protocol

Compact GPS Tracker takes whatever posts its batches to its webhook: the integration doesn't care what hardware or firmware sends them. This page is for anyone building a sender for their own tracker, an ESP32 board of another make, or another platform altogether. It describes what goes over the wire and how the integration treats it, and is the reference the decoder (`custom_components/compact_gps_tracker/compact.py`) follows.

Two encoders exist to start from:

- [`scripts/compact_sender.py`](../scripts/compact_sender.py) in this repository: a short, standard-library Python encoder and sender, also a way to try the integration without hardware (`python3 scripts/compact_sender.py <webhook URL> <latitude> <longitude>` posts a heartbeat there).
- `components/compact_gps_uplink/compact.h` in [raetha/esphome-freematics](https://github.com/raetha/esphome-freematics): the C++ encoder the ESPHome dongles use, a plain header with no ESPHome dependencies, and the ESPHome component around it (batching, retries, the card queue, Wi-Fi and cellular).

## The design in short

A tracker records positions and events as they happen, keeps them until delivered, and now and then posts the waiting ones as one batch: an HTTPS `POST` to the device's webhook URL. Each record says only what changed since the one before, so a record while driving is about 11 bytes. Home Assistant answers with an empty body, or a letter for each request it has waiting for the device: that's the only way to reach a tracker behind a carrier's NAT or asleep. Nothing is polled, and a sender decides how often to post: the ESPHome dongles post every 4½ minutes while driving and at once on a trip's start or stop.

## Transport

- **URL:** the webhook URL Home Assistant shows when the device is added: through Home Assistant Link (`https://hooks.nabu.casa/...`) or Home Assistant's own external HTTPS address (`https://<host>/api/webhook/<id>`). The webhook ID is the device's only key: keep it secret, out of logs.
- **Request:** `POST` with the batch as standard base64 text (with padding), `Content-Type: text/plain`. Base64 because Home Assistant Link relays a body as a UTF-8 string, which raw binary doesn't survive. At most 64 KB of base64 per request.
- **Answer:**
  - `202` with an empty body, or a body of request letters (below): the whole batch was taken.
  - `200` to a batch: nothing took it. Home Assistant says this itself for a webhook it doesn't know, which this one is while Home Assistant starts, until the integration has loaded. Keep the records and send them again later. (Before 0.3.0 the integration answered `200` to a batch it took. To work with those versions too, take a `200` as an acknowledgement until the first `202`, as the ESPHome dongles do. Remember that per address, Home Assistant Link's and the local one.)
  - `400`: the body isn't a batch this version can read (it's logged in Home Assistant). Sending it again won't help.
  - `413`: over 64 KB.
  - A wrong webhook ID gets the same empty `200`: Home Assistant doesn't reveal which webhooks exist. If a device keeps getting it, check the URL.
  - Anything else, or no answer: keep the records and send them again later.
- **Repeats are safe:** a record no newer than the newest one already taken is dropped as a repeat (a trip's start or stop arriving late is the exception: it still counts). So when an answer is lost, send the same records again.
- **A record dated more than a day ahead** of Home Assistant's clock is skipped, with a line in Home Assistant's log, and the answer is still `202`: taken, it would make everything after it look like a repeat. Send no records until the device knows the time.

## A batch

All integers are little-endian.

| Bytes | What |
| --- | --- |
| 1 | Version: `1` |
| 2 | Sequence number: one more than the last batch's, wrapping at 65535. Start at a random number each boot. Only counted (a gap shows in diagnostics as a missed batch or a restart); a repeat keeps its number or takes a new one, either is fine. |
| 4 | Base time: Unix seconds, UTC, normally the first record's time |
| the rest | Records, oldest first, up to the end of the body |

An empty batch (header only) is valid and changes nothing; it still gets the answer, so a device can post one just to collect requests.

## A record

| Field | When | What |
| --- | --- | --- |
| Flags | always | 1 byte: bits 0 and 1 the kind (0 fix, 1 trip start, 2 trip stop, 3 heartbeat); `0x04` POSITION, `0x08` ALTITUDE, `0x10` BATTERY, `0x20` EXTRAS; the top two bits 0 (a batch with them set is refused) |
| Time | always | varint: seconds since the previous record's time (the first record: since the base time). Never negative: records are oldest first. |
| Latitude, longitude | POSITION | Each a zigzag varint: the change in millionths of a degree since the last record that had a position in this batch (the first: from 0, so the whole value) |
| Speed | POSITION | 1 byte, km/h (0 to 255) |
| Course | POSITION | 1 byte, degrees ÷ 2 (0 to 179) |
| Satellites | POSITION | 1 byte |
| HDOP | POSITION | 1 byte, HDOP × 10, capped at 255. Home Assistant shows HDOP × 5 m as the location's accuracy, so send a real value: 0 claims perfect accuracy. |
| Altitude | POSITION and ALTITUDE | zigzag varint: metres, the change since the last record with an altitude in this batch (the first: from 0). ALTITUDE without POSITION is refused. |
| Battery | BATTERY | 1 byte: the supply or vehicle voltage × 10 (0 to 25.5 V) |
| Extras | EXTRAS | a count byte, then that many extras (below) |

A **varint** is unsigned LEB128: 7 bits a byte, low bits first, the top bit set on every byte but the last; at most 5 bytes. **Zigzag** maps a signed number to an unsigned one with small magnitudes kept small (0, −1, 1, −2, 2 become 0, 1, 2, 3, 4): `(n << 1) ^ (n >> 63)` to encode, `(z >> 1) ^ -(z & 1)` to decode.

A record without POSITION keeps the device where it was: a heartbeat with no fix (a garage), or a trip's start dated before the first fix.

### Kinds

- **Fix:** a position during a trip.
- **Trip start:** the trip began at this record's time. It fires a trip started event and the moving sensor turns on. Date it when the vehicle really started moving, even if that's before the first fix; it may then have no position.
- **Trip stop:** the trip ended at this record's time (when the vehicle stopped, not when the stop was decided). It fires a trip stopped event with the trip's totals and the vehicle's values (extras 7, 8, 10 to 17, 22 and 24).
- **Heartbeat:** parked and alive.

A device that has no notion of trips can send only fixes and heartbeats: the tracker and sensors still work, without trip events.

### Extras

An extra is a tag byte, then its value. The tag's low 6 bits are the extra's id; its top 2 bits the value's size: `0` one byte, `1` two bytes, `2` four bytes, `3` a length byte, then that many bytes (text). So a reader skips any extra it doesn't know, and new ones never break older readers. An extra whose size doesn't match the table is ignored.

| Id | Size | What | Notes |
| --- | --- | --- | --- |
| 1 | 1, signed | Temperature, °C | the device's own |
| 2 | 1, signed | Cellular signal, dBm | |
| 3 | 1 | A crash's peak acceleration beyond gravity, 0.1 g | fires an impact event |
| 4 | 2 | Next report within, minutes | going to sleep: Home Assistant expects the next report by then (plus 15 minutes) instead of within 45 minutes |
| 5 | text | Model | with 6 and 9, the device's identity: send it on the first record of each batch until a batch carrying it has been taken, once per boot. The model names the device in Home Assistant; one starting `ONE+` is listed as made by Freematics. |
| 6 | text | Firmware version | |
| 7 | 4 | Trip distance, metres | on a trip stop |
| 8 | 1 | Trip top speed, km/h | on a trip stop |
| 9 | text, 6 bytes | MAC address | links the device with the same device from other integrations (ESPHome's) |
| 10 | 1 | Fuel level, % | the vehicle's values, on a trip stop |
| 11 | 1 | Hybrid or EV battery, % | |
| 12 | 4 | Odometer, metres | |
| 13 | 1 | Check engine light, 0 or 1 | |
| 14 | 1 | Stored fault codes, a count | |
| 15 | text | VIN | with the identity, and again when it changes |
| 16 | text | Stored fault codes, space-separated | with a count above 0 |
| 17 | text | Pending fault codes, space-separated | empty for none; left out when not read |
| 18 | text | The running firmware image's ID | ESPHome images only: enables firmware updates through the integration |
| 19 | 1 | A crash's change of speed, km/h | with 3 |
| 20 | 1 | Rollover, 1 | fires a rollover event |
| 21 | 4 | Cellular data used since power-on, bytes | |
| 22 | text | Permanent fault codes, space-separated | like 17 |
| 24 | 1, signed | Outside temperature, °C | the vehicle's, on a trip stop (23 is reserved) |

Ids up to 63 fit; ask (an issue in this repository) before using a new one, so two senders never give it different meanings.

## A worked example

A trip start in New York with the device's identity, then a fix 10 s later about 11 m north and 8 m east at 30 km/h heading east, as batch 7. The decoder's tests check these bytes (`tests/test_protocol.py`).

```text
01 07 00 80 38 47 69                      version 1, sequence 7, base time 1766275200 (2025-12-21 00:00 UTC)
35                                        flags: start (1), POSITION, BATTERY, EXTRAS
00                                        0 s after the base time
90 e9 e9 26                               latitude +40712776 (zigzag 81425552)
ab f7 c9 46                               longitude -74005974 (zigzag 148011947)
00 00 09 09                               0 km/h, course 0, 9 satellites, HDOP 0.9
7e                                        12.6 V
02                                        2 extras
c5 0f 45 78 61 6d 70 6c 65 20 74 72 61 63 6b 65 72   model (5, text): "Example tracker"
c6 03 30 2e 31                            firmware (6, text): "0.1"
04                                        flags: fix (0), POSITION
0a                                        10 s later
c8 01 c8 01                               latitude +100, longitude +100 (millionths of a degree)
1e 2d 09 09                               30 km/h, course 90, 9 satellites, HDOP 0.9
```

On the wire, that's `AQcAgDhHaTUAkOnpJqv3yUYAAAkJfgLFD0V4YW1wbGUgdHJhY2tlcsYDMC4xBArIAcgBHi0JCQ==`.

## Requests in the answer

Each letter is a request the user made in Home Assistant, waiting for the device. A sender acts on the ones it supports and ignores the rest; letters it doesn't know are for features it doesn't have.

| Letter | Request | How long it's sent |
| --- | --- | --- |
| `A` | Stay awake for a while (the device's own timed setting) | once |
| `L` | Upload the log (log chunks, below) | until the log has arrived, or the user withdraws it |
| `U`, `W` | Install the firmware update waiting in Home Assistant, over any network (`U`) or over Wi-Fi only (`W`) | until the device reports running it |
| `C` | Clear the log | once, after any log upload asked with it |
| `R` | Restart | once, after any log upload asked with it |

## Optional parts

These go beyond tracking. The ESPHome firmware uses them; a new sender can leave them out.

- **Home Assistant's local address (`?H`):** a body of base64 `?H` gets the webhook's URL on Home Assistant's local network (404 when Home Assistant doesn't know one). On the home network, posting there skips Home Assistant Link. Check it answers a real request before trusting it: a phone's hotspot accepted connections to the address and never answered.
- **Log upload:** after an `L`, the device posts its log in chunks: base64 of byte `2`, a file byte (0 the current file, 1 the one before; `0x80` set when it starts over rather than resumes), the offset (uint32), the file's size (uint32), then the data. Start at file 1, offset 0, then file 0. `200` takes a chunk; `409` with `@<file>,<offset>` says where to go on (a chunk out of step, or an upload resumed after sleep); `400` refuses it. The user gets a notification with a download link when it's complete.
- **Firmware updates (`?F`):** for ESPHome images (extra 18). Each device has a firmware key (32 hex digits, shown in the integration) that its build holds. Once it's ready to download, it posts base64 of `?F <time> <proof>`: the Unix time, and HMAC-SHA256 of `?F <time>` keyed with the firmware key's 16 bytes, as 64 lowercase hex digits. A request more than 5 minutes from Home Assistant's clock, or no newer than the last one taken, gets `403`, as does a wrong proof; so the key never travels, and each request works once. A good one gets the update's letters, a newline, then `<md5> <size> <url>`: the image's MD5, size and a download link (`404` when no install waits). The device downloads, checks and installs it, then reports the new image's ID.

## Security

The webhook ID is a device's credential for everything but its firmware: whoever has the URL can post records as the device and collect its requests. A sender keeps the URL as secret as its network passwords: out of logs, error messages and anything posted for support. Firmware images get a second key, because an ESPHome image holds the secrets it was built with (Wi-Fi passwords, API keys, the webhook URL itself): the link to one goes only to a request that proves the firmware key, which lives only in the device's build and Home Assistant, and the image is served at that link (a 128-bit random key of its own) only until the device runs it. The integration never logs either key, and redacts both from diagnostics.

## Compatibility

The version byte changes only for a change an older reader would misread. Within version 1, new kinds of information arrive as new extras, which older integrations skip. The integration keeps reading every version a released device sends.
