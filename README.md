# IQ-9075 RTSP AI Detection Flask Dashboard

This project runs the Qualcomm IQ-9075 RTSP AI detection GStreamer pipeline and a Flask dashboard in the same Python process.

## Project Purpose

The dashboard keeps the original RTSP H.264 decode, Qualcomm AI inference, metadata muxing, and overlay display path, while adding an MJPEG stream for browser viewing.

The current implementation includes:

- RTSP input through `rtspsrc`
- H.264 depayload, parse, and hardware decode
- Qualcomm AI detection with `qtimlvconverter`, `qtimltflite`, and `qtimlpostprocess`
- Detection metadata merge with `qtimetamux`
- Bounding box overlay with `qtivoverlay`
- Optional HDMI/Wayland output with `waylandsink`
- Browser live view from `jpegenc ! appsink`
- Detection metadata parsing with `qtimlmetaparser module=json`
- Metadata debug state exposed through `/status`
- SQLite event storage with snapshot capture and event cleanup APIs
- Online config validation, config version backups, and rollback
- Local file management for models, labels, videos, and config assets

SQLite storage, event tables, and snapshots are implemented through `db.py`, `/api/events*`, and the configured `snapshot_dir`.

## System Architecture

`app.py` creates the Flask application and owns one shared `GstWorker` instance. Flask routes start and stop the pipeline, expose the latest JPEG frame, manage runtime configuration, manage local model/video files, and expose event management APIs. The GStreamer pipeline runs in a background thread with its own `GLib.MainLoop`.

`gst_worker.py` owns:

- `pipeline`
- `loop`
- worker `thread`
- bus message callback
- video appsink `new-sample` callback
- metadata appsink `new-sample` callback
- shared `latest_jpeg` buffer
- latest raw/JSON metadata state
- event and snapshot counters
- auto-restart state
- `threading.Lock` protection for JPEG frame access

`db.py` owns the SQLite event schema, lightweight schema metadata, and query indexes used by the dashboard event views.

## GStreamer Pipeline Concept

The base video path is:

```text
rtspsrc
  -> rtph264depay
  -> capsfilter video/x-h264,colorimetry=bt709
  -> h264parse
  -> v4l2h264dec
  -> capsfilter video/x-raw,format=NV12
  -> tee
```

The display and metadata merge path is:

```text
tee
  -> queue_0
  -> qtimetamux
  -> metadata_tee
  -> queue_overlay
  -> qtivoverlay
  -> display_tee
```

The AI branch is:

```text
tee
  -> queue_2
  -> qtimlvconverter
  -> queue_3
  -> qtimltflite
  -> queue_4
  -> qtimlpostprocess
  -> capsfilter text/x-raw
  -> queue_5
  -> qtimetamux
```

The metadata parser branch starts after `qtimetamux` and before `qtivoverlay`:

```text
metadata_tee
  -> queue_metadata
  -> qtimlmetaparser module=json
  -> metadata_appsink
```

The `display_tee` output branches are:

```text
display_tee
  -> queue_display
  -> waylandsink
```

```text
display_tee
  -> queue_flask
  -> videoconvert
  -> jpegenc
  -> appsink
```

The video `appsink` receives JPEG bytes after `qtivoverlay`, so the Flask stream shows the detection boxes already drawn on the frame. The metadata `appsink` receives JSON text from `qtimlmetaparser` and stores the latest raw payload and parsed JSON in worker state.

## Installation

On the IQ-9075 target, install the system packages first. PyGObject / GI and the Qualcomm GStreamer plugins should come from apt packages on the target image, not from a generic Python wheel.

```bash
sudo apt update
sudo apt install -y \
  python3 python3-pip python3-venv python3-gi python3-gi-cairo \
  gir1.2-gstreamer-1.0 \
  gstreamer1.0-tools gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-qcom-good gstreamer1.0-plugins-qcom-bad \
  gstreamer1.0-plugins-qcom-mlvconverter \
  gstreamer1.0-plugins-qcom-mltflite \
  gstreamer1.0-plugins-qcom-mlpostprocess \
  gstreamer1.0-plugins-qcom-mlmetaparser \
  gstreamer1.0-plugins-qcom-metamux \
  gstreamer1.0-plugins-qcom-voverlay \
  gstreamer1.0-plugins-qcom-vcomposer \
  gstreamer1.0-plugins-qcom-vtransform \
  gstreamer1.0-plugins-qcom-qmmfsrc \
  nmap iproute2 curl
```

Optional tools for local database inspection and PyGObject source builds:

```bash
sudo apt install -y sqlite3 build-essential pkg-config libcairo2-dev libgirepository1.0-dev
```

Install Python dependencies. If `PyGObject` is already provided by apt and pip cannot build it, install only Flask or use a virtual environment created with `--system-site-packages`.

```bash
python3 -m pip install -r requirements.txt
```

The QTI packages above provide the project-specific GStreamer elements:

| Element | Apt package |
| --- | --- |
| `rtspsrc`, `v4l2h264dec`, `jpegenc`, `qtdemux` | `gstreamer1.0-plugins-qcom-good` |
| `h264parse`, `waylandsink` | `gstreamer1.0-plugins-qcom-bad` |
| `appsink`, `videoconvert` support | `gstreamer1.0-plugins-base` |
| `qtimlvconverter` | `gstreamer1.0-plugins-qcom-mlvconverter` |
| `qtimltflite` | `gstreamer1.0-plugins-qcom-mltflite` |
| `qtimlpostprocess` | `gstreamer1.0-plugins-qcom-mlpostprocess` |
| `qtimlmetaparser` | `gstreamer1.0-plugins-qcom-mlmetaparser` |
| `qtimetamux` | `gstreamer1.0-plugins-qcom-metamux` |
| `qtivoverlay` | `gstreamer1.0-plugins-qcom-voverlay` |
| `qtivcomposer` | `gstreamer1.0-plugins-qcom-vcomposer` |
| `qtivtransform` | `gstreamer1.0-plugins-qcom-vtransform` |
| `qtiqmmfsrc` | `gstreamer1.0-plugins-qcom-qmmfsrc` |

Verify the required plugins after installation:

```bash
gst-inspect-1.0 rtspsrc rtph264depay qtdemux h264parse v4l2h264dec
gst-inspect-1.0 qtimlvconverter qtimltflite qtimlpostprocess
gst-inspect-1.0 qtimetamux qtimlmetaparser qtivoverlay qtivcomposer qtivtransform
gst-inspect-1.0 appsink jpegenc videoconvert waylandsink qtiqmmfsrc
```

Edit `config.json` for your camera and model paths:

```json
{
  "rtsp_url": "rtsp://192.168.7.161/ch01/1",
  "model_path": "/etc/models/yolox_quantized.tflite",
  "label_path": "/etc/labels/yolox.json",
  "detection_module": "yolov8",
  "confidence_threshold": 75.0,
  "enable_wayland_display": true,
  "enable_flask_stream": true,
  "flask_debug": false,
  "admin_api_token": "",
  "flask_host": "0.0.0.0",
  "flask_port": 5000
}
```

`flask_debug` should stay `false` for deployment, especially when `flask_host` is `0.0.0.0`.

`admin_api_token` is optional. When it is non-empty, management endpoints such as config apply/rollback, file upload/download/delete, source changes, RTSP scan, event deletion, and process restart require the token through `X-Admin-Token`, `admin_api_token` form data, query string, or JSON payload. Leave it empty only on trusted local networks.

## Run

From this directory:

```bash
python3 app.py
```

Open the dashboard:

```text
http://<IQ9075_IP>:5000
```

Use the Start Pipeline and Stop Pipeline buttons to control the GStreamer worker. The dashboard refreshes pipeline status once per second while the live view continues to use `/video_feed`.

## Pipeline Status

Check the current worker and pipeline state with:

```bash
curl http://<IQ9075_IP>:5000/status
```

Example response:

```json
{
  "running": true,
  "pipeline_state": "PLAYING",
  "frame_count": 123,
  "latest_frame_size": 45678,
  "last_frame_time": "2026-05-25T12:34:56.789012+00:00",
  "last_error_message": null,
  "metadata_count": 10,
  "last_metadata_time": "2026-05-25T12:34:56.789012+00:00",
  "latest_metadata_raw": "{...}",
  "latest_metadata_json": {},
  "last_detection_summary": "1 detections: person 0.91",
  "metadata_parse_error": null
}
```

`latest_metadata_raw` is truncated to 2000 characters in `/status` to keep polling lightweight. The raw payload may include a trailing NUL from `qtimlmetaparser`; parsing strips trailing NUL and whitespace before `json.loads()`. `latest_metadata_json` is converted to JSON-safe values before Flask serializes it.

`frame_count`, `latest_frame_size`, and `last_frame_time` are updated by the video `appsink` `new-sample` callback after each JPEG frame. The worker logs one line every 100 JPEG frames:

```text
Got JPEG frame count=100 size=45678
```

`metadata_count`, `last_metadata_time`, `latest_metadata_raw`, `latest_metadata_json`, `last_detection_summary`, and `metadata_parse_error` are updated by the metadata `appsink` callback. The worker logs one line every 100 metadata buffers:

```text
Got metadata count=100 size=1234
```

## MJPEG Stream

The browser view uses:

```text
http://<IQ9075_IP>:5000/video_feed
```

You can also test it directly with:

```bash
curl -I http://<IQ9075_IP>:5000/video_feed
```

Expected content type:

```text
multipart/x-mixed-replace; boundary=frame
```

## Debug Flow

Confirm Flask is listening:

```bash
curl -i http://<IQ9075_IP>:5000/status
```

A healthy Flask process returns `HTTP/1.1 200 OK` and a JSON body. If this fails, check that `python3 app.py` is still running and that `flask_host` / `flask_port` in `config.json` match the address you are testing.

Confirm the MJPEG endpoint header:

```bash
curl -I http://<IQ9075_IP>:5000/video_feed
```

Expected content type:

```text
Content-Type: multipart/x-mixed-replace; boundary=frame
```

Confirm `appsink` is receiving JPEG frames:

```bash
curl http://<IQ9075_IP>:5000/status
```

`frame_count` should increase, `latest_frame_size` should be greater than 0, and `last_frame_time` should update. The Flask log should also print `Got JPEG frame count=xxx size=xxx` every 100 frames.

If `waylandsink` has video but Flask has no video, the issue is likely on the `display_tee -> queue_flask -> videoconvert -> jpegenc -> appsink` branch. Check `videoconvert` / `jpegenc` caps negotiation with GStreamer debug logging.

## Debug Commands

Verify that required GStreamer plugins exist:

```bash
gst-inspect-1.0 rtspsrc
gst-inspect-1.0 v4l2h264dec
gst-inspect-1.0 qtimlvconverter
gst-inspect-1.0 qtimltflite
gst-inspect-1.0 qtimlpostprocess
gst-inspect-1.0 qtimetamux
gst-inspect-1.0 qtimlmetaparser
gst-inspect-1.0 qtivoverlay
gst-inspect-1.0 appsink
gst-inspect-1.0 jpegenc
```

Run Flask with GStreamer debug logging:

```bash
GST_DEBUG=2 python3 app.py
```

Increase logging for a specific element if needed:

```bash
GST_DEBUG=qtimltflite:4,qtimlpostprocess:4,qtimetamux:4,qtivoverlay:4 python3 app.py
```

Version 2 metadata debug logging:

```bash
GST_DEBUG=*:2,qtimlpostprocess:4,qtimetamux:4,qtimlmetaparser:4,qtivoverlay:4 python3 app.py
```

## Common Troubleshooting

If the dashboard opens but no video appears, confirm the pipeline is running and that the RTSP URL in `config.json` is reachable from the IQ-9075 device.

If the app fails while creating an element, run the matching `gst-inspect-1.0` command. Missing Qualcomm elements usually mean the target image does not include the required multimedia or AI plugin package.

If Wayland output does not appear on HDMI, confirm Weston is running and the environment matches the target image. The worker defaults to:

```bash
XDG_RUNTIME_DIR=/dev/socket/weston
WAYLAND_DISPLAY=wayland-1
```

If Flask debug mode starts two pipelines, confirm `app.py` still uses:

```python
use_reloader=False
```

If `/video_feed` connects but never shows frames, confirm `enable_flask_stream` is `true` and that `jpegenc ! appsink` is linked after `qtivoverlay`. Also check `/status`: if `frame_count` stays at 0 while `waylandsink` shows video, focus on `videoconvert` / `jpegenc` caps negotiation in the Flask branch.

If `frame_count` increases but `metadata_count` stays at 0, likely causes include:

- `qtimlpostprocess` is not producing detection results
- `confidence_threshold` is too high
- `qtimlmetaparser` is inserted at the wrong metadata location for the target image
- `qtimlmetaparser module=json` does not support the current metadata format
- The AI branch is not successfully running inference
- The model, labels, or `detection_module` setting does not match

Check metadata state directly:

```bash
curl http://<IQ9075_IP>:5000/status
```

Look for `metadata_count`, `last_metadata_time`, `latest_metadata_raw`, `latest_metadata_json`, `last_detection_summary`, and `metadata_parse_error`.

## Version 4 Model Profile Switching

Version 4 supports switching a complete model profile from the dashboard. A profile contains:

- `display_name`
- `model_path`
- `label_path`
- `detection_module`
- `confidence_threshold`
- `description`

Example configuration:

```json
{
  "active_model": "yolox",
  "models": {
    "yolox": {
      "display_name": "YOLOX Quantized",
      "model_path": "/etc/models/yolox_quantized.tflite",
      "label_path": "/etc/labels/yolox.json",
      "detection_module": "yolov8",
      "confidence_threshold": 75.0,
      "description": "Default Qualcomm sample object detection model"
    }
  }
}
```

To add a model, add a new entry under `models` with a unique model id, then choose it from the dashboard Model Profile section.

Model switching intentionally restarts the pipeline instead of hot swapping. The safe flow is:

```text
stop GStreamer pipeline -> update active_model -> reload config -> start GStreamer pipeline
```

The switch route validates `model_path`, `label_path`, `detection_module`, and `confidence_threshold` before saving the new active model. If a path does not exist, the dashboard keeps the current model and shows the error in Model Switch Error.

Check the active model through the APIs:

```bash
curl http://<IQ9075_IP>:5000/status
curl http://<IQ9075_IP>:5000/api/models
```

Switch a model with curl:

```bash
curl -X POST -H 'Content-Type: application/json' \
  -d '{"model_id":"yolox"}' \
  http://<IQ9075_IP>:5000/models/switch
```

Common model switching issues:

- `model_path` does not exist on the target
- `label_path` does not exist on the target
- `detection_module` does not match the model output
- The pipeline fails to reach PLAYING after restart
- The metadata parser emits JSON, but the event parser does not yet support the new model schema

## Version 3 Detection Events

Version 3 stores parsed detection metadata as SQLite events and can save the current MJPEG frame as a snapshot when an event is inserted.

Set `enable_event_db` to `false` from `config.json` or the dashboard Event Storage setting to disable event persistence. When disabled, the worker does not write detection events to SQLite and does not create event snapshots; event APIs return empty results without reading the database.

The event database defaults to:

```text
events.db
```

Snapshots default to:

```text
static/snapshots
```

The database schema is:

```sql
CREATE TABLE IF NOT EXISTS detection_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    mode_id TEXT,
    class_name TEXT,
    confidence REAL,
    x INTEGER,
    y INTEGER,
    width INTEGER,
    height INTEGER,
    snapshot_path TEXT,
    raw_metadata TEXT,
    created_at TEXT NOT NULL
);
```

The worker parses common metadata shapes before writing events:

```json
{"objects":[{"label":"person","confidence":0.91,"bbox":{"x":120,"y":80,"width":300,"height":500}}]}
```

```json
{"detections":[{"class_name":"person","score":0.91,"box":[120,80,300,500]}]}
```

```json
[{"label":"person","confidence":0.91,"x":120,"y":80,"width":300,"height":500}]
```

The Qualcomm JSON observed on target is also supported:

```json
{"object_detection":[{"label":"keyboard","confidence":89.58,"rectangle":{"x":0.41,"y":0.61,"width":0.43,"height":0.18}}]}
```

Normalized rectangle values are converted to pixel coordinates when the latest JPEG dimensions can be read. If dimensions are unavailable, normalized values are converted to integer percentages.

Duplicate event pressure is reduced with `event_cooldown_seconds`: the same class is written at most once per cooldown window. `max_events_per_metadata` caps how many detections one metadata payload can insert.

Check recent events through the API:

```bash
curl http://<IQ9075_IP>:5000/api/events
curl http://<IQ9075_IP>:5000/api/events?limit=10
curl http://<IQ9075_IP>:5000/status
```

Inspect the SQLite database directly:

```bash
sqlite3 events.db
.tables
SELECT * FROM detection_events ORDER BY id DESC LIMIT 10;
```

If `metadata_count` increases but `event_count` does not, likely causes include:

- The metadata JSON format is not yet supported by the event parser
- No `objects`, `detections`, `object_detection`, `results`, or list-shaped detections are present
- Event cooldown filtered repeated detections
- `max_events_per_metadata` limited inserts
- SQLite insert failed
- Snapshot write path lacks permission

If snapshots do not display:

- Confirm `static/snapshots` exists
- Confirm file permissions allow Flask to read the JPEG files
- Confirm `snapshot_path` starts with `static/snapshots/`
- Open `http://<IQ9075_IP>:5000/<snapshot_path>` directly

## Not Implemented Yet

- Model upload
- Automatic model directory scanning
- Hot swap without pipeline restart
- Per-model metadata parser selection
- More precise Qualcomm metadata schema handling
- ROI intrusion detection
- Event filtering UI
- Settings UI
- systemd service
