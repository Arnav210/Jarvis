# Operations

## RFID reader API

`jarvis-rfid-api.service` is a minimal authenticated listener for a remote
Raspberry Pi reader. It exposes only `/api/rfid/scan` and `/api/rfid/status`;
both require the `X-API-Key` configured by `JARVIS_RFID_API_KEY`. Keep the
vision dashboard on its private interface instead of exposing it to the LAN.

Install the service template under `~/.config/systemd/user/`, then set
`JARVIS_RFID_API_KEY`, `JARVIS_RFID_BIND`, and `JARVIS_RFID_PORT` in the
private `~/.config/jarvis/jarvis.env` file. The safe default bind address is
`127.0.0.1`; select a LAN interface explicitly for a remote reader.

```bash
cp systemd/user/jarvis-rfid-api.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now jarvis-rfid-api.service
```

Check it without disclosing the key in shell history by loading the private
environment file first:

```bash
set -a; source ~/.config/jarvis/jarvis.env; set +a
curl -H "X-API-Key: $JARVIS_RFID_API_KEY" \
  "http://${JARVIS_RFID_BIND}:${JARVIS_RFID_PORT}/api/rfid/status"
```

These checks are silent and read-only.

```bash
cd "$HOME/Jarvis"
systemctl --user is-active jarvis-wake.service
systemctl --user is-active jarvis-sam3.service
systemctl --user status jarvis-stream.service --no-pager
pgrep -af "$HOME/Jarvis"
readlink -f Masks/latest
python3 -m json.tool Masks/latest/manifest.json | head -80
journalctl --user -u jarvis-wake.service -n 50 --no-pager
journalctl --user -u jarvis-sam3.service -n 80 --no-pager
du -sh Footage Masks
```

## Source validation

With test dependencies installed in a development environment:

```bash
python tools/check_repository.py --history
python tools/run_checks.py
systemd-analyze --user verify systemd/user/*.service
```

The audit does not import optional vision modules. Some load models at import time.
The regression runner isolates state and uses synthetic media with silent output.
Service validation checks templates only and does not install or start them.

## Before a commit

```bash
git status --short
git diff
git diff --cached --name-only
git diff --cached
```

Do not trigger audio playback, alarms, volume changes, camera capture, enrollment, or destructive cleanup as part of routine health verification.

## Command console

`jarvis-status --open` opens the desktop view without recording or playback. `jarvis-status` views it in the current terminal; press Q to close the view. Check `$XDG_RUNTIME_DIR/jarvis-status/window.log` if a desktop window fails to open. The console uses the existing desktop session and opens no network port.


## Automatic room observations

`jarvis-capture.timer` takes one picture every ten minutes from 8:10 AM
through 3:40 PM, including both endpoints, Monday through Friday in America/Los_Angeles
(Pacific time, following daylight saving changes). This is 46 scheduled
pictures per weekday; no scheduled pictures are taken overnight or on weekends.
The photo command also rejects manual captures on Saturdays and Sundays in Pacific time
before accessing the camera. There is no weekend override.
Each complete picture is published atomically to `Footage/`. The existing
`jarvis-sam3.service` processes it into `Masks/runs/`, then the object monitor
saves the people count for the website's daily occupancy graph. Processing
can take several minutes. Failed camera captures do not publish partial files. When the shared local
camera feed is active, snapshots reuse it so the room stream can continue.
Both the shared feed and direct-camera fallback request 1920x1080 MJPEG at 30 fps.
JPEG frames are copied without re-encoding, preserving the camera output and
avoiding an additional lossy compression step. Existing pictures stay unchanged.
After changing feed settings, reload `jarvis-camera-feed.service` on a weekday;
verify the dimensions of the next scheduled saved photo rather than triggering
an extra capture.
The timer does not replay missed pictures after downtime.

Install the two `systemd/user/jarvis-capture.*` files in
`~/.config/systemd/user/`, then run `systemctl --user daemon-reload` and
`systemctl --user enable --now jarvis-capture.timer`. The watcher must include
`moved_to` events for atomic capture publishing. Restart it after updating
`bin/run_sam.sh`. User lingering is enabled on the live host so the timer
continues without an SSH session. Camera permissions currently come from the
active Ubuntu desktop login: keep toby logged into the desktop and the Mac
mini awake. Logging out or rebooting to the login screen can remove webcam
access until the next desktop login.

Check the schedule with `systemctl --user list-timers jarvis-capture.timer`.
Check failures with `journalctl --user -u jarvis-capture.service` and
`journalctl --user -u jarvis-sam3.service`. Pause scheduled capture with
`systemctl --user disable --now jarvis-capture.timer`; resume with
`systemctl --user enable --now jarvis-capture.timer`. Originals and generated
masks remain private ignored runtime files. There is no automatic retention
cleanup; monitor disk space as the archive grows.


### Website capture status

The live capture-status panel reads systemd timer/service state and saved pictures
without opening the webcam. It displays the next actual timer trigger, the last
picture's analysis, and today's scheduled-slot progress separately from other
pictures. A picture within the minute after a scheduled slot satisfies that slot;
misses before the timer was enabled are excluded. Missing captures have a
one-minute grace period, and incomplete analysis is flagged after 15 minutes.
Unknown scheduler state is displayed as unavailable. The panel always describes
today's live system, even when the gallery is displaying a historical date.


### Inspecting individual detections

The capture viewer supports selecting an individual saved mask by clicking the
picture or using the keyboard-accessible object list. Pixel hits respect the
category switches; overlapping masks prefer the smaller bounding box and remain
selectable in the list. Inspection dims the background and displays the saved
detection score and capture time. Numbers are local to one capture, not tracked
identities. Inspecting stops Follow latest until the user resumes it. The
inspection endpoints only read original images, manifests, and raw masks; they
do not capture new images, run SAM3, or alter monitoring counts.

## Spoken room information

The local assistant recognizes these read-only questions before generic AI or
music handling:

- How many people are in the room?
- What was today's highest occupancy?
- When was the room busiest?
- When was the last picture taken?
- How many pictures were analyzed today?

`src/jarvis/assistant/room_info.py` reads `/api/occupancy` and
`/api/capture-status` from the existing dashboard. Its default base URL is
`http://100.116.50.193:8000`; override `JARVIS_ROOM_API_URL` in the assistant's
environment if the dashboard moves. It bypasses HTTP proxies, uses a three-second
request timeout and limits response size. The dashboard must be running and
reachable; this feature does not start it or change its access policies.

Answers use the backend's room timezone, report capture/observation time, and
qualify counts as estimates. Latest counts older than fifteen minutes are
explicitly described as old. Empty days are unknown, not zero. Daily peaks are
computed from valid saved observations for the current room day; tied peaks use
the first observed time and mention the tie. Analysis totals count saved captures
with a completed people-count observation, including manual captures, rather
than counting change events or scheduled slots. Partial history is identified.
Dashboard failures produce an unavailable-data answer rather than AI guessing.
No capture, recording, dashboard control, or mask modification is performed.

`bin/jarvis-listen` launches the assistant router for each transcript, so these
source updates apply on the next command without restarting the microphone or
camera services. Silent regression coverage is in `tests/unit_room_info.py`.

## People count and overlapping detections

From the person-overlap update onward, `object_monitor.py` counts every SAM3
`person` detection with a score of at least 0.50. Bounding-box overlap and
containment do not remove person detections. Duplicate suppression still applies
to other object categories. This deliberately trusts SAM3's separate person
masks, including heavily overlapping boxes; genuinely duplicate person masks may
therefore inflate the estimate.

New per-capture reports record
`person_count_method: sam3_score_0.50_no_overlap_filter`. The running watcher
launches the monitor afresh after each successful analysis, so the next completed
capture uses this rule without a service restart or an extra photograph. Existing
reports and historical counts retain their original values; no historical
capture, event, or inventory record is rewritten by this source change.
The website and spoken room questions consume the newly saved counts as usual.

## Website face privacy

**Currently disabled at the user's request.** Website images are served without
face blurring. The implementation below is retained for future refinement.
Set FACE_BLUR_ENABLED in Jarvis-Web/backend/server.py to control processing;
update the frontend labels and image cache versions when enabling it again.

When enabled:

Website photographs, thumbnails, expanded views, saved/filtered overlays, and
selected-object highlights are redacted on the server. OpenCV YuNet detects faces
locally on each original photograph; expanded face regions are strongly blurred
on every rendered view. No face recognition, identities, or embeddings are used.

The former unrestricted /runs static mount is replaced by an allowlisted image
route. Manifests, raw masks, arbitrary capture files, and backups are unavailable
there. Images are withheld if the detector fails, the model is missing or invalid,
or the source photograph cannot be checked. Face regions and processed images use
bounded in-memory caches. Responses use no-store and updated image URLs avoid old
browser cache entries. Previously saved or cached copies cannot be recalled.

Originals in Footage/ and Masks/ remain private and unchanged for local analysis.
This feature covers Jarvis-Web images, not separate camera streams, desktop image
viewers, or host filesystem access. Automatic detection can miss small, obscured,
or angled faces; face blur is not a guarantee of anonymity.

Runtime dependencies: OpenCV with FaceDetectorYN, NumPy, Pillow, and FastAPI.
Model: models/face-privacy/face_detection_yunet_2023mar.onnx from the official
opencv/opencv_zoo models/face_detection_yunet directory.
Required SHA256:
8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4.
The model and its license stay in the ignored models/ directory.

## Mask contour display

The website renders available individual masks with a 22% transparent fill and
thin outlines following their actual pixel boundaries, including holes and
separate components. Object inspection uses the same contours with a stronger
outline. Labels remain near each mask. No SAM3 predictions, saved masks, capture
files, or inference settings are changed. Older captures without individual
mask data can only show their previously saved overlay.

## Website live view

The Live section starts only when a viewer chooses Start live view. It forwards
video from the existing loopback feed through the same website origin, with no
audio, disk recording, new listening port, or camera-service startup. Stop, tab
hiding, page departure, and connection failure disconnect and clear the image.
The preview forwards at most five native JPEG frames per second without changing
the capture schedule or full-resolution saved photos. If face privacy is enabled,
live viewing is withheld rather than bypassing that policy.
