"""Constants for the Compact GPS Tracker integration."""

from __future__ import annotations

from base64 import b64encode
from typing import Final

DOMAIN: Final = "compact_gps_tracker"

CONF_WEBHOOK_ID: Final = "webhook_id"
CONF_CLOUDHOOK: Final = "cloudhook"

# A dongle's largest batch is about 1.4 KB as base64, a log chunk up to 64 KB
# (48 KB of log with its header, which the dongle sends, streamed from its
# card, halving it when this answers 413); anything bigger is neither. Home
# Assistant Link passes larger bodies.
MAX_BODY: Final = 65536

# A record dated further ahead than this is a wrong clock's, not news: taken,
# it would make every later record look like a repeat until that day came.
MAX_AHEAD: Final = 24 * 3600

# HDOP times the error of one satellite range (about 5 m for a consumer
# receiver): the usual estimate of horizontal accuracy.
METRES_PER_HDOP: Final = 5.0

EVENT_TRIP_STARTED: Final = "trip_started"
EVENT_TRIP_STOPPED: Final = "trip_stopped"
EVENT_IMPACT: Final = "impact"
EVENT_ROLLOVER: Final = "rollover"

# A dongle that's awake reports at least every heartbeat (15 minutes by
# default), so a longer silence means it's out of coverage or off. Before it
# sleeps it says when it reports next; it gets this much longer than that.
AWAKE_SILENCE: Final = 45 * 60  # seconds
SLEEP_GRACE: Final = 15 * 60  # seconds
# On a trip the dongle posts a batch every 4.5 minutes (ha_send_interval); while
# batches keep coming within this, it's reporting live.
LIVE_WINDOW: Final = 10 * 60  # seconds
# Even asleep a dongle reports with each standby heartbeat (every 6 hours by
# default), so one a whole day past its next report due is unplugged,
# broken or out of coverage for that long: its values are a day stale and its
# entities go unavailable until it reports again.
UNAVAILABLE_AFTER: Final = 24 * 3600  # seconds past the next report due
DEFAULT_MODEL: Final = "GPS tracker"  # until the device says which
# The maker, by the start of the model the device reports
MANUFACTURERS: Final = {"ONE+": "Freematics"}

# Requests waiting for the dongle: each a letter in the answer to its next
# batch (the answer is empty when none waits). The dongle can't be reached
# otherwise: it posts, Home Assistant answers.
# Stay awake a while (the dongle's timed Stay awake switch): sent once
REQUEST_KEEP_AWAKE: Final = "A"
# Upload the log (over Wi-Fi): sent with every answer until the log is here
REQUEST_UPLOAD_LOG: Final = "L"
# Install the uploaded firmware image, over any network or over Wi-Fi only:
# sent with every answer until the dongle reports running it (only with its
# uplink-ha-firmware.yaml); the dongle asks for the image's link once it can
# download it (OFFER_PREFIX)
REQUEST_UPDATE: Final = "U"
REQUEST_UPDATE_WIFI: Final = "W"
REQUESTS_UPDATE: Final = frozenset({REQUEST_UPDATE, REQUEST_UPDATE_WIFI})
# Clear the log on the dongle's card, before an upload asked with it: sent once
REQUEST_CLEAR_LOG: Final = "C"
# Restart (two seconds after the answer): sent once
REQUEST_RESTART: Final = "R"
# Wait while a log upload is asked: the log first, then these
HELD_FOR_LOG: Final = frozenset({REQUEST_CLEAR_LOG, REQUEST_RESTART})
# Requests the dongle acts on when it gets them: dropped once sent
REQUESTS_ONCE: Final = frozenset(
    {REQUEST_KEEP_AWAKE, REQUEST_CLEAR_LOG, REQUEST_RESTART}
)
KNOWN_REQUESTS: Final = frozenset(
    {REQUEST_UPLOAD_LOG, *REQUESTS_UPDATE, *REQUESTS_ONCE}
)

# The dongle's request for the waiting firmware update's MD5 and link:
# "?F <Unix time> <proof>", base64-encoded like every body (a batch's starts
# "A", its version byte), the proof HMAC-SHA256 of "?F <time>" with the
# dongle's firmware key (firmware.offer_proof); any body whose base64 starts
# like "?F"'s is taken as one
OFFER_PREFIX: Final = b64encode(b"?F")[:3]
# A request this far from Home Assistant's clock is refused (seconds), as is
# one no newer than the last taken: each proof works once
OFFER_WINDOW: Final = 300
# The key a dongle proves it has before it gets the firmware link (32 hex
# digits): the webhook URL alone doesn't get the image, which holds the
# secrets it was built with
CONF_FIRMWARE_KEY: Final = "firmware_key"
# The dongle's request for Home Assistant's local address for its webhook,
# to send everything to on its home network instead of through Home Assistant Link: "?H"
LOCAL_REQUEST: Final = b64encode(b"?H")

# Options: a firmware image to upload, whether it may download over cellular,
# and removing the uploaded image
CONF_FIRMWARE: Final = "firmware"
CONF_UPDATE_OVER_CELLULAR: Final = "update_over_cellular"
CONF_REMOVE_FIRMWARE: Final = "remove_firmware"
