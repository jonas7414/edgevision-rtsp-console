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

SQLite storage, metadata parsing, and snapshots are intentionally not implemented yet.

## System Architecture

`app.py` creates the Flask application and owns one shared `GstWorker` instance. Flask routes only start, stop, and read the latest JPEG frame. The GStreamer pipeline runs in a background thread with its own `GLib.MainLoop`.

`gst_worker.py` owns:

- `pipeline`
- `loop`
- worker `thread`
- bus message callback
- appsink `new-sample` callback
- shared `latest_jpeg` buffer
- `threading.Lock` protection for JPEG frame access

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

`appsink` receives JPEG bytes after `qtivoverlay`, so the Flask stream shows the detection boxes already drawn on the frame.

## Installation

On the IQ-9075 target, install GStreamer and GI bindings from the system packages. PyGObject is commonly provided by apt instead of pip:

```bash
sudo apt install python3-gi gir1.2-gstreamer-1.0
```

Install Python dependencies:

```bash
python3 -m pip install -r requirements.txt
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
  "flask_host": "0.0.0.0",
  "flask_port": 5000
}
```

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
  "last_error_message": null
}
```

`frame_count`, `latest_frame_size`, and `last_frame_time` are updated by the `appsink` `new-sample` callback after each JPEG frame. The worker logs one line every 100 JPEG frames:

```text
Got JPEG frame count=100 size=45678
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

## Not Implemented Yet

- SQLite event storage
- Detection metadata parser
- Snapshot capture
