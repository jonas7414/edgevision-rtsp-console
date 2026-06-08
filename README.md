# EdgeVision RTSP Console

EdgeVision RTSP Console is a Flask-based edge AI operations console for Qualcomm IQ-9075 / QTI GStreamer pipelines. It provides live RTSP, local video, and camera preview; AI model switching; detection event storage; snapshot management; runtime health telemetry; and bilingual web controls.

The project is designed for target devices that include Qualcomm GStreamer AI plugins such as `qtimlvconverter`, `qtimltflite`, `qtimlpostprocess`, `qtimlmetaparser`, `qtimetamux`, and `qtivoverlay`.

## Features

- RTSP, local video file, and local camera input sources.
- Qualcomm GStreamer AI inference pipelines managed from Flask.
- Browser live preview through JPEG frames served by the backend.
- Optional HDMI / Wayland display output.
- Runtime model mode switching from the dashboard.
- Supported modes: object detection, classification, pose detection, segmentation, mono depth, and parallel inference.
- SQLite detection event storage with snapshot capture.
- Event storage switch to disable all database writes and event snapshots.
- Event and snapshot management pages with filtering, deletion, and cleanup APIs.
- Config editor with validation, version backup, and rollback.
- File manager for model, label, video, and config assets.
- RTSP subnet scanning helper.
- Hardware metrics API and dashboard charts.
- Auto-restart controls for source and pipeline errors.
- English and Traditional Chinese UI.
- Optional admin token protection for management endpoints.

## Architecture

The application runs Flask and the GStreamer worker in the same Python process.

```text
Browser UI
  -> Flask routes and APIs in app.py
  -> Shared GstWorker instance in gst_worker.py
  -> GStreamer pipeline and GLib main loop
  -> SQLite event storage in db.py
  -> Runtime config handled by config_manager.py
```

Main files:

| File | Purpose |
| --- | --- |
| `app.py` | Flask app, API routes, config management, file management, event APIs, and page rendering. |
| `gst_worker.py` | GStreamer pipeline construction, worker thread, frame callbacks, metadata parsing, event insertion, snapshots, and auto-restart state. |
| `config_manager.py` | Config defaults, normalization, validation, source changes, model mode changes, and runtime setting helpers. |
| `db.py` | SQLite schema, event insert/query/delete helpers, indexes, and schema metadata. |
| `rtsp_scanner.py` | Lightweight RTSP subnet scan helper. |
| `templates/` | Flask HTML templates. |
| `static/` | CSS, JavaScript, uploads, and snapshots. |

## Supported Modes

Configured modes live under `modes` in `config.json`.

| Mode | ID | Notes |
| --- | --- | --- |
| Object Detection | `OBJECT_DETECTION` | Uses metadata parsing and can store detection events. |
| Classification | `CLASSIFICATION` | Classifies scenes; metadata event parsing is disabled by default. |
| Pose Detection | `POSE_DETECTION` | HRNet pose overlay mode. |
| Segmentation | `SEGMENTATION` | Semantic segmentation overlay mode. |
| Mono Depth | `MONO_DEPTH` | MiDaS mono depth visualization. |
| Parallel Inference | `PARALLEL` | Runs object detection, classification, segmentation, and mono depth side by side. |

Parallel inference is compute-heavy. On IQ-9075-class hardware it may keep the accelerator and CPU busy even when the web preview FPS is throttled.

## Pipeline Overview

The standard RTSP object detection path is:

```text
rtspsrc
  -> rtph264depay
  -> h264parse
  -> v4l2h264dec
  -> video/x-raw,format=NV12
  -> tee
```

The AI branch is:

```text
tee
  -> qtimlvconverter
  -> qtimltflite
  -> qtimlpostprocess
  -> text/x-raw
  -> qtimetamux
```

The metadata branch is:

```text
qtimetamux
  -> qtimlmetaparser module=json
  -> appsink name=metadata_appsink
```

The browser preview branch is:

```text
display output
  -> qtivoverlay / qtivtransform
  -> videoconvert
  -> jpegenc
  -> appsink name=video_appsink
  -> /latest_frame.jpg
```

When overlays are available, the browser preview receives the processed frame after the overlay stage.

## Requirements

This project is intended to run on a Qualcomm IQ-9075 target image with QTI GStreamer plugins installed.

Python dependencies:

```text
Flask
PyGObject
```

System-level dependencies should come from the target image packages where possible. Do not rely on generic PyGObject wheels for the target runtime.

Install the common runtime packages:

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

Optional tools:

```bash
sudo apt install -y sqlite3 build-essential pkg-config libcairo2-dev libgirepository1.0-dev
```

Verify important GStreamer elements:

```bash
gst-inspect-1.0 rtspsrc rtph264depay qtdemux h264parse v4l2h264dec
gst-inspect-1.0 qtimlvconverter qtimltflite qtimlpostprocess
gst-inspect-1.0 qtimetamux qtimlmetaparser qtivoverlay qtivcomposer qtivtransform
gst-inspect-1.0 appsink jpegenc videoconvert waylandsink qtiqmmfsrc
```

## Quick Start

Clone the repository:

```bash
git clone git@github.com:jonas7414/edgevision-rtsp-console.git
cd edgevision-rtsp-console
```

Create a virtual environment. On the target, `--system-site-packages` is useful when PyGObject is installed by apt:

```bash
python3 -m venv .venv --system-site-packages
. .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Create or edit `config.json`:

```bash
cp config.template.json config.json
```

Set the source, active mode, model paths, and label paths in `config.json`.

Start the server:

```bash
python3 app.py
```

Open the dashboard:

```text
http://<DEVICE_IP>:5000
```

## Configuration

The runtime configuration is stored in `config.json`. The app normalizes older config formats, but the current format uses a top-level `source`, `active_mode`, `modes`, event settings, Flask settings, preview settings, and auto-restart settings.

Minimal example:

```json
{
  "active_mode": "OBJECT_DETECTION",
  "source": {
    "type": "rtsp",
    "rtsp_url": "rtsp://192.168.7.161/ch01/1",
    "rtsp_latency": 100,
    "rtsp_protocol": "tcp",
    "video_path": "",
    "video_loop": true,
    "camera_id": 0,
    "camera_width": 1280,
    "camera_height": 720,
    "camera_framerate": "30/1"
  },
  "enable_wayland_display": true,
  "enable_flask_stream": true,
  "enable_event_db": true,
  "enable_snapshot": true,
  "db_path": "events.db",
  "snapshot_dir": "static/snapshots",
  "event_cooldown_seconds": 2.0,
  "snapshot_interval_seconds": 10.0,
  "max_events_per_metadata": 20,
  "flask_host": "0.0.0.0",
  "flask_port": 5000,
  "flask_debug": false,
  "admin_api_token": ""
}
```

Important fields:

| Field | Description |
| --- | --- |
| `active_mode` | Current inference mode ID. |
| `source.type` | One of `rtsp`, `video`, or `camera`. |
| `source.rtsp_url` | RTSP stream URL used when `source.type` is `rtsp`. |
| `source.rtsp_protocol` | RTSP transport, usually `tcp` or `udp`. |
| `source.video_path` | Local video path used when `source.type` is `video`. |
| `enable_wayland_display` | Enables local display output through `waylandsink` where supported. |
| `enable_flask_stream` | Enables the browser preview branch. |
| `enable_event_db` | Enables SQLite event writes. When false, event database reads return empty results and the worker does not write events or event snapshots. |
| `enable_snapshot` | Enables snapshot capture when events are inserted. |
| `snapshot_interval_seconds` | Minimum interval between snapshots for the same class or mode. |
| `preview_fps` | Browser preview throttle settings for video, RTSP, and heavy modes. |
| `auto_restart` | Restart behavior after source or pipeline errors. |
| `admin_api_token` | Optional token required by management endpoints when non-empty. |

Keep `flask_debug` set to `false` for deployment, especially when binding to `0.0.0.0`.

## Dashboard Pages

| Page | Path | Purpose |
| --- | --- | --- |
| Dashboard | `/` | Live view, start/stop controls, source controls, mode controls, runtime state, events summary, hardware metrics, and debug panel. |
| Model Config | `/model-settings` | Config editor, validation, config versions, rollback, file manager, and snapshot settings. |
| Events | `/events` | Event table, filters, event storage switch, snapshot preview, deletion, and cleanup. |
| Models compatibility | `/models` | Compatibility route for model management. |

The UI supports English and Traditional Chinese. Language selection is stored in browser local storage and is shared across pages.

## Runtime Controls

Start the pipeline:

```bash
curl -X POST http://<DEVICE_IP>:5000/start
```

Stop the pipeline:

```bash
curl -X POST http://<DEVICE_IP>:5000/stop
```

Switch mode:

```bash
curl -X POST http://<DEVICE_IP>:5000/modes/switch \
  -H "Content-Type: application/json" \
  -d '{"mode_id":"OBJECT_DETECTION"}'
```

Change source:

```bash
curl -X POST http://<DEVICE_IP>:5000/source \
  -H "Content-Type: application/json" \
  -d '{"source_type":"rtsp","rtsp_url":"rtsp://192.168.7.161/ch01/1","rtsp_protocol":"tcp","rtsp_latency":100}'
```

Disable event storage:

```bash
curl -X POST http://<DEVICE_IP>:5000/settings/events \
  -H "Content-Type: application/json" \
  -d '{"enable_event_db":false}'
```

When `admin_api_token` is configured, protected endpoints accept the token through `X-Admin-Token`, JSON body, form data, or query string.

Example:

```bash
curl -X POST http://<DEVICE_IP>:5000/stop \
  -H "X-Admin-Token: <TOKEN>"
```

## APIs

| Endpoint | Method | Description |
| --- | --- | --- |
| `/status` | GET | Current pipeline state, frame counters, metadata state, source config, active mode, errors, and event/snapshot settings. |
| `/latest_frame.jpg` | GET | Latest JPEG frame for browser preview. Returns `204` when no frame is available. |
| `/video_feed` | GET | MJPEG-style streaming endpoint. |
| `/api/system/hardware-metrics` | GET | Hardware temperature, CPU frequency, and memory metrics collected from system files. |
| `/api/modes` | GET | Active mode and configured modes. |
| `/api/models` | GET | Compatibility endpoint for model data. |
| `/api/source/config` | GET | Current source and available uploaded videos. |
| `/api/rtsp/scan` | GET/POST | Scan a subnet for RTSP candidates. |
| `/api/config/current` | GET | Current config text and summary. |
| `/api/config/validate` | POST | Validate config JSON without applying it. |
| `/api/config/apply` | POST | Validate, backup, apply, and reload config. |
| `/api/config/versions` | GET | List config backups. |
| `/api/config/versions/<id>` | GET | Read a config backup. |
| `/api/config/versions/rollback` | POST | Restore a config backup. |
| `/api/events` | GET | Recent detection events. |
| `/api/events/manage` | GET | Filtered event management data and snapshot storage stats. |
| `/api/events/delete` | POST/DELETE | Delete selected events, optionally deleting snapshots. |
| `/api/events/cleanup` | POST | Delete old events and snapshots. |
| `/api/events/clear` | POST/DELETE | Clear all events. |
| `/api/files` | GET | List files under allowed roots. |
| `/api/files/upload` | POST | Upload a file to an allowed root. |
| `/api/files/download` | POST | Download a remote file into an allowed root. |
| `/api/files/delete` | POST/DELETE | Delete a file from an allowed root. |
| `/admin/restart` | POST | Restart the Flask process. |

## Events and Snapshots

Object detection metadata is parsed from `qtimlmetaparser module=json`. The worker supports common metadata shapes such as:

```json
{
  "objects": [
    {
      "label": "person",
      "confidence": 0.91,
      "bbox": {"x": 120, "y": 80, "width": 300, "height": 500}
    }
  ]
}
```

Qualcomm-style metadata with `object_detection` and `rectangle` fields is also supported.

Event pressure is controlled by:

- `event_cooldown_seconds`: limits duplicate event inserts for the same class.
- `max_events_per_metadata`: limits how many detections one metadata buffer can insert.
- `snapshot_interval_seconds`: limits snapshot frequency.
- Per-mode `enable_snapshot`: disables snapshots for selected modes.
- Top-level `enable_event_db`: disables all event database writes and event snapshot creation.

When event storage is disabled, the app keeps running normally but event APIs return empty event lists and the worker skips SQLite inserts.

## Troubleshooting

### No browser preview

Check status:

```bash
curl http://<DEVICE_IP>:5000/status
```

Look at:

- `running`
- `pipeline_state`
- `frame_count`
- `latest_frame_size`
- `last_error_message`
- `last_bus_message`
- `preview_fps`

If `/latest_frame.jpg` returns `204`, the Flask preview branch has not produced a frame yet.

### GStreamer `qtdemux0 Internal data stream error` or `not-linked`

This usually means the local video file branch failed to link or decode. Confirm the video file exists and can be discovered:

```bash
gst-discoverer-1.0 <video-file>
```

Also verify that the file contains a supported video stream and that the pipeline mode supports local video for the selected model.

### Metadata is received but no events are stored

Check:

- `enable_event_db` is true.
- Active mode supports metadata events.
- `metadata_count` is increasing.
- `metadata_parse_error` is empty.
- The metadata JSON contains supported detection keys.
- `event_cooldown_seconds` is not suppressing duplicates.
- `max_events_per_metadata` is not too low.

### Snapshots do not appear

Check:

- `enable_event_db` is true.
- `enable_snapshot` is true.
- Active mode `enable_snapshot` is true.
- `snapshot_dir` exists and is writable.
- `snapshot_interval_seconds` is not suppressing new snapshots.
- The event row has a `snapshot_path`.

### CPU usage is high

Parallel inference runs several AI branches at once and can keep compute resources busy. Lowering web preview FPS reduces browser and JPEG work, but it does not reduce the AI pipeline workload. Switch to a single mode if you need lower compute load.

### Wayland display does not show output

Check:

- `enable_wayland_display` is true.
- The target session has a valid Wayland display.
- `WAYLAND_DISPLAY` is correct for the target image.
- The selected source and mode are compatible with the local display branch.

### Missing GStreamer elements

Run:

```bash
gst-inspect-1.0 <element-name>
```

Missing Qualcomm elements usually mean the target image does not include the required QTI multimedia or AI plugin package.

## Development Checks

Python syntax check:

```bash
python3 -m py_compile app.py gst_worker.py config_manager.py db.py rtsp_scanner.py
```

JavaScript syntax checks:

```bash
node --check static/js/dashboard.js
node --check static/js/events.js
node --check static/js/model_settings.js
```

Run locally on the target:

```bash
python3 app.py
```

## Security Notes

- Set `admin_api_token` when exposing the dashboard outside a trusted local network.
- Keep `flask_debug` disabled for deployment.
- Uploaded and downloaded files are constrained to allowed project roots, but operators should still avoid untrusted model, label, config, and video files.
- Event snapshots may contain sensitive camera imagery. Review retention and cleanup policies before production use.

## Repository

GitHub:

```text
https://github.com/jonas7414/edgevision-rtsp-console
```
