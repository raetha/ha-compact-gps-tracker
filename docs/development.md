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

## Branches and releases

`main` holds releases only: one squash-merged pull request per release from `dev`. Work lands on `dev`; experiments on `try/<topic>` branches. CI (`.github/workflows/build.yml`) runs on every push and pull request: hassfest and HACS validation, the changelog and Markdown checks, ruff, mypy and the tests. A push to `dev` that changes what ships publishes a test build as a GitHub pre-release (`<version>-dev.<n>`, its zip's manifest stamped with that version); a push to `main` publishes the release when its version has no tag yet (not while `DRAFT` exists) and resets `dev` to `main`.

Repository settings for the owner: a ruleset on `main` (no deletion or force pushes, pull requests, squash only, the `CI passed` check required), squash merging only with head branches deleted automatically, a classic protection rule on `dev` that allows force pushes (for the reset) and forbids deletion.
