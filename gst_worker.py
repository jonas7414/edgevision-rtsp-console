#!/usr/bin/env python3

import base64
import html
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gst, GLib

from config_manager import get_active_model_profile, normalize_config, validate_active_model
from db import init_db, insert_detection_event


_GST_INIT_LOCK = threading.Lock()
_GST_INITIALIZED = False


def _ensure_gst_initialized():
    global _GST_INITIALIZED
    with _GST_INIT_LOCK:
        if not _GST_INITIALIZED:
            Gst.init(None)
            _GST_INITIALIZED = True


def _create_element(factory_name, name):
    element = Gst.ElementFactory.make(factory_name, name)
    if not element:
        raise RuntimeError(f"Failed to create {factory_name} named {name}")
    return element


def _link_elements(link_orders, elements):
    for link_order in link_orders:
        src = None
        for element_name in link_order:
            dest = elements[element_name]
            if src and not src.link(dest):
                raise RuntimeError(
                    f"Failed to link {src.get_name()} with {dest.get_name()}"
                )
            src = dest


class GstWorker:
    def __init__(self, config):
        self.base_dir = Path(__file__).resolve().parent
        self.model_switch_error = None
        self._apply_config(config)
        self.latest_jpeg = None
        self.frame_lock = threading.Lock()
        self.frame_condition = threading.Condition(self.frame_lock)
        self.latest_jpeg_sequence = 0
        self.pipeline = None
        self.loop = None
        self.thread = None
        self.bus = None
        self._state_lock = threading.Lock()
        self._running = False
        self.last_frame_time = None
        self.latest_frame_size = 0
        self.frame_count = 0
        self.latest_metadata_raw = None
        self.latest_metadata_json = None
        self.metadata_count = 0
        self.last_metadata_time = None
        self.last_detection_summary = None
        self.metadata_parse_error = None
        self.last_error_message = None
        self.pipeline_state = "STOPPED"
        self.event_count = 0
        self.last_event_time = None
        self.last_event_class = None
        self.last_event_snapshot = None
        self.last_event_error = None
        self.last_event_by_class = {}

        self._refresh_model_status()
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        if self.enable_event_db:
            try:
                init_db(self.db_path)
            except Exception as exc:
                self.last_event_error = f"DB init failed: {exc}"

        _ensure_gst_initialized()
        self._setup_wayland_environment()

    def _apply_config(self, config):
        self.config = normalize_config(config)
        self.active_profile = get_active_model_profile(self.config)
        self.enable_event_db = bool(self.config.get("enable_event_db", True))
        self.enable_snapshot = bool(self.config.get("enable_snapshot", True))
        self.db_path = self._resolve_project_path(self.config.get("db_path", "events.db"))
        self.snapshot_dir_config = self.config.get("snapshot_dir", "static/snapshots")
        self.snapshot_dir = self._resolve_project_path(self.snapshot_dir_config)
        self.event_cooldown_seconds = float(self.config.get("event_cooldown_seconds", 2.0))
        self.max_events_per_metadata = int(self.config.get("max_events_per_metadata", 20))

    def update_config(self, config):
        with self._state_lock:
            self._apply_config(config)
            self._refresh_model_status()

    def _refresh_model_status(self):
        self.active_model_id = self.active_profile.get("model_id")
        self.active_model_name = self.active_profile.get("display_name")
        self.model_path = self.active_profile.get("model_path")
        self.label_path = self.active_profile.get("label_path")
        self.detection_module = self.active_profile.get("detection_module")
        self.confidence_threshold = self.active_profile.get("confidence_threshold")

    def set_model_switch_error(self, message):
        with self._state_lock:
            self.model_switch_error = message

    def _resolve_project_path(self, path_value):
        path = Path(path_value)
        if path.is_absolute():
            return path
        return self.base_dir / path

    def _relative_project_path(self, path):
        return path.relative_to(self.base_dir).as_posix()

    def start(self):
        ok, error = validate_active_model(self.config, check_files=True)
        with self._state_lock:
            if not ok:
                self.model_switch_error = error
                self.last_error_message = error
                self.pipeline_state = "ERROR"
                return False
            self.model_switch_error = None
            if self._running:
                return True

            self.thread = threading.Thread(
                target=self._run_pipeline,
                name="gst-worker",
                daemon=True,
            )
            self._running = True
            self.thread.start()
            return True

    def stop(self):
        with self._state_lock:
            pipeline = self.pipeline
            loop = self.loop

        if pipeline:
            pipeline.send_event(Gst.Event.new_eos())

        if loop and loop.is_running():
            GLib.idle_add(loop.quit)

        thread = self.thread
        if thread and thread.is_alive():
            thread.join(timeout=5)

        with self._state_lock:
            if self.pipeline:
                self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = None
            self.loop = None
            self.bus = None
            self.thread = None
            self._running = False

    def is_running(self):
        with self._state_lock:
            return self._running

    def get_latest_jpeg(self):
        with self.frame_lock:
            return self.latest_jpeg

    def wait_for_next_jpeg(self, last_sequence, timeout=1.0):
        with self.frame_condition:
            self.frame_condition.wait_for(
                lambda: self.latest_jpeg_sequence != last_sequence or not self._running,
                timeout=timeout,
            )
            return self.latest_jpeg, self.latest_jpeg_sequence

    def get_last_error(self):
        with self._state_lock:
            return self.last_error_message

    def get_status(self):
        with self._state_lock:
            return {
                "running": self._running,
                "pipeline_state": self.pipeline_state,
                "frame_count": self.frame_count,
                "latest_frame_size": self.latest_frame_size,
                "last_frame_time": self.last_frame_time,
                "last_error_message": self.last_error_message,
                "metadata_count": self.metadata_count,
                "last_metadata_time": self.last_metadata_time,
                "latest_metadata_raw": self._truncate_text(self.latest_metadata_raw),
                "latest_metadata_json": self._make_json_safe(self.latest_metadata_json),
                "last_detection_summary": self.last_detection_summary,
                "metadata_parse_error": self.metadata_parse_error,
                "event_count": self.event_count,
                "last_event_time": self.last_event_time,
                "last_event_class": self.last_event_class,
                "last_event_snapshot": self.last_event_snapshot,
                "last_event_error": self.last_event_error,
                "active_model_id": self.active_model_id,
                "active_model_name": self.active_model_name,
                "model_path": self.model_path,
                "label_path": self.label_path,
                "detection_module": self.detection_module,
                "confidence_threshold": self.confidence_threshold,
                "model_switch_error": self.model_switch_error,
            }

    def _run_pipeline(self):
        pipeline = None
        loop = None
        bus = None

        try:
            pipeline = Gst.Pipeline.new("rtsp-ai-dashboard-pipeline")
            if not pipeline:
                raise RuntimeError("Failed to create GStreamer pipeline")

            self._construct_pipeline(pipeline)

            loop = GLib.MainLoop()
            bus = pipeline.get_bus()
            bus.add_signal_watch()
            bus.connect("message", self._on_bus_message, loop)

            with self._state_lock:
                self.pipeline = pipeline
                self.loop = loop
                self.bus = bus
                self.frame_count = 0
                self.latest_frame_size = 0
                self.last_frame_time = None
                self.latest_metadata_raw = None
                self.latest_metadata_json = None
                self.metadata_count = 0
                self.last_metadata_time = None
                self.last_detection_summary = None
                self.metadata_parse_error = None
                self.event_count = 0
                self.last_event_time = None
                self.last_event_class = None
                self.last_event_snapshot = None
                self.last_event_error = None
                self.last_event_by_class = {}
                self.last_error_message = None
                self.pipeline_state = "STARTING"

            pipeline.set_state(Gst.State.PLAYING)
            loop.run()

        except Exception as exc:
            with self._state_lock:
                self.last_error_message = str(exc)
                self.pipeline_state = "ERROR"
            print(f"GStreamer worker error: {exc}")

        finally:
            if pipeline:
                pipeline.set_state(Gst.State.NULL)
            if bus:
                bus.remove_signal_watch()

            with self.frame_condition:
                self.latest_jpeg = None
                self.latest_jpeg_sequence += 1
                self.frame_condition.notify_all()

            with self._state_lock:
                self.pipeline = None
                self.loop = None
                self.bus = None
                self._running = False
                if self.pipeline_state not in ("ERROR", "EOS"):
                    self.pipeline_state = "STOPPED"

    def _construct_pipeline(self, pipe):
        elements = {
            "rtspsrc": _create_element("rtspsrc", "rtspsrc"),
            "rtph264depay": _create_element("rtph264depay", "rtph264depay"),
            "capsfilter_0": _create_element("capsfilter", "rtph264depaycaps"),
            "h264parse": _create_element("h264parse", "h264parser"),
            "v4l2h264dec": _create_element("v4l2h264dec", "v4l2h264decoder"),
            "deccaps": _create_element("capsfilter", "deccaps"),
            "tee": _create_element("tee", "split"),
            "queue_0": _create_element("queue", "queue_0"),
            "metamux": _create_element("qtimetamux", "metamux"),
            "metadata_tee": _create_element("tee", "metadata_tee"),
            "queue_overlay": _create_element("queue", "queue_overlay"),
            "overlay": _create_element("qtivoverlay", "overlay"),
            "display_tee": _create_element("tee", "display_tee"),
            "queue_metadata": _create_element("queue", "queue_metadata"),
            "metaparser": _create_element("qtimlmetaparser", "metaparser"),
            "metadata_appsink": _create_element("appsink", "metadata_appsink"),
            "queue_2": _create_element("queue", "queue_2"),
            "mlvconverter": _create_element("qtimlvconverter", "converter"),
            "queue_3": _create_element("queue", "queue_3"),
            "mltflite": _create_element("qtimltflite", "inference"),
            "queue_4": _create_element("queue", "queue_4"),
            "mlvdetection": _create_element("qtimlpostprocess", "detection"),
            "capsfilter_1": _create_element("capsfilter", "metamuxmetacaps"),
            "queue_5": _create_element("queue", "queue_5"),
        }

        enable_wayland = self.config.get("enable_wayland_display", True)
        enable_flask = self.config.get("enable_flask_stream", True)

        if enable_wayland:
            elements.update(
                {
                    "queue_display": _create_element("queue", "queue_display"),
                    "display": _create_element("waylandsink", "display"),
                }
            )

        if enable_flask:
            elements.update(
                {
                    "queue_flask": _create_element("queue", "queue_flask"),
                    "videoconvert": _create_element("videoconvert", "videoconvert"),
                    "jpegenc": _create_element("jpegenc", "jpegenc"),
                    "appsink": _create_element("appsink", "appsink"),
                }
            )

        if not enable_wayland:
            elements.update(
                {
                    "queue_fakesink": _create_element("queue", "queue_fakesink"),
                    "fakesink": _create_element("fakesink", "fakesink"),
                }
            )

        self._configure_elements(elements)

        for element in elements.values():
            pipe.add(element)

        link_orders = [
            [
                "rtph264depay",
                "capsfilter_0",
                "h264parse",
                "v4l2h264dec",
                "deccaps",
                "tee",
                "queue_0",
                "metamux",
                "metadata_tee",
                "queue_overlay",
                "overlay",
                "display_tee",
            ],
            [
                "tee",
                "queue_2",
                "mlvconverter",
                "queue_3",
                "mltflite",
                "queue_4",
                "mlvdetection",
                "capsfilter_1",
                "queue_5",
                "metamux",
            ],
            [
                "metadata_tee",
                "queue_metadata",
                "metaparser",
                "metadata_appsink",
            ],
        ]

        if enable_wayland:
            link_orders.append(["display_tee", "queue_display", "display"])
        if enable_flask:
            link_orders.append(
                ["metadata_tee", "queue_flask", "videoconvert", "jpegenc", "appsink"]
            )
        if not enable_wayland:
            link_orders.append(["display_tee", "queue_fakesink", "fakesink"])

        _link_elements(link_orders, elements)

        elements["rtspsrc"].connect(
            "pad-added", self._on_rtsp_pad_added, elements["rtph264depay"]
        )

    def _configure_elements(self, elements):
        Gst.util_set_object_arg(elements["rtspsrc"], "location", self.config["rtsp_url"])

        Gst.util_set_object_arg(
            elements["capsfilter_0"],
            "caps",
            "video/x-h264,colorimetry=bt709",
        )
        Gst.util_set_object_arg(elements["h264parse"], "config-interval", "1")

        Gst.util_set_object_arg(elements["v4l2h264dec"], "capture-io-mode", "dmabuf")
        Gst.util_set_object_arg(elements["v4l2h264dec"], "output-io-mode", "dmabuf")
        Gst.util_set_object_arg(elements["deccaps"], "caps", "video/x-raw,format=NV12")

        Gst.util_set_object_arg(elements["mltflite"], "delegate", "external")
        Gst.util_set_object_arg(
            elements["mltflite"],
            "external-delegate-path",
            "libQnnTFLiteDelegate.so",
        )
        Gst.util_set_object_arg(
            elements["mltflite"],
            "external-delegate-options",
            "QNNExternalDelegate,backend_type=htp,htp_precision=(string)1;",
        )
        Gst.util_set_object_arg(elements["mltflite"], "model", self.active_profile["model_path"])

        threshold = float(self.active_profile.get("confidence_threshold", 75.0))
        settings = f'{{"confidence": {threshold:.1f}}}'
        Gst.util_set_object_arg(elements["mlvdetection"], "settings", settings)
        Gst.util_set_object_arg(elements["mlvdetection"], "results", "4")
        Gst.util_set_object_arg(
            elements["mlvdetection"],
            "module",
            self.active_profile.get("detection_module", "yolov8"),
        )
        Gst.util_set_object_arg(
            elements["mlvdetection"], "labels", self.active_profile["label_path"]
        )

        Gst.util_set_object_arg(elements["capsfilter_1"], "caps", "text/x-raw")
        Gst.util_set_object_arg(elements["metaparser"], "module", "json")
        Gst.util_set_object_arg(elements["overlay"], "engine", "gles")

        if "display" in elements:
            Gst.util_set_object_arg(elements["display"], "sync", "false")
            Gst.util_set_object_arg(elements["display"], "fullscreen", "true")

        if "appsink" in elements:
            Gst.util_set_object_arg(elements["appsink"], "emit-signals", "true")
            Gst.util_set_object_arg(elements["appsink"], "sync", "false")
            Gst.util_set_object_arg(elements["appsink"], "max-buffers", "1")
            Gst.util_set_object_arg(elements["appsink"], "drop", "true")
            elements["appsink"].connect("new-sample", self._on_new_sample)

        Gst.util_set_object_arg(elements["metadata_appsink"], "emit-signals", "true")
        Gst.util_set_object_arg(elements["metadata_appsink"], "sync", "false")
        Gst.util_set_object_arg(elements["metadata_appsink"], "max-buffers", "1")
        Gst.util_set_object_arg(elements["metadata_appsink"], "drop", "true")
        elements["metadata_appsink"].connect("new-sample", self._on_metadata_sample)

        if "fakesink" in elements:
            Gst.util_set_object_arg(elements["fakesink"], "sync", "false")

        for queue_name in (
            "queue_display",
            "queue_flask",
            "queue_fakesink",
            "queue_metadata",
        ):
            if queue_name in elements:
                Gst.util_set_object_arg(elements[queue_name], "leaky", "downstream")
                Gst.util_set_object_arg(elements[queue_name], "max-size-buffers", "2")
                Gst.util_set_object_arg(elements[queue_name], "max-size-bytes", "0")
                Gst.util_set_object_arg(elements[queue_name], "max-size-time", "0")

    def _on_rtsp_pad_added(self, elem, pad, dest):
        caps = pad.get_current_caps() or pad.query_caps(None)
        structure_name = caps.get_structure(0).get_name() if caps and caps.get_size() else ""
        if "rtp" not in pad.get_name() and structure_name != "application/x-rtp":
            return

        sink_pad = dest.get_static_pad("sink")
        if sink_pad and not sink_pad.is_linked():
            result = pad.link(sink_pad)
            if result != Gst.PadLinkReturn.OK:
                print(
                    f"Failed to link {elem.get_name()} to {dest.get_name()}: {result}"
                )

    def _on_new_sample(self, sink):
        sample = sink.emit("pull-sample")
        if not sample:
            return Gst.FlowReturn.ERROR

        buffer = sample.get_buffer()
        if not buffer:
            return Gst.FlowReturn.ERROR

        jpeg_bytes = buffer.extract_dup(0, buffer.get_size())
        frame_size = len(jpeg_bytes)
        frame_time = datetime.now(timezone.utc).isoformat()
        with self.frame_condition:
            self.latest_jpeg = jpeg_bytes
            self.latest_jpeg_sequence += 1
            self.frame_condition.notify_all()
        with self._state_lock:
            self.frame_count += 1
            self.latest_frame_size = frame_size
            self.last_frame_time = frame_time
            frame_count = self.frame_count

        if frame_count % 100 == 0:
            print(f"Got JPEG frame count={frame_count} size={frame_size}")

        return Gst.FlowReturn.OK

    def _on_metadata_sample(self, sink):
        sample = sink.emit("pull-sample")
        if not sample:
            return Gst.FlowReturn.ERROR

        buffer = sample.get_buffer()
        if not buffer:
            return Gst.FlowReturn.ERROR

        success, map_info = buffer.map(Gst.MapFlags.READ)
        if not success:
            return Gst.FlowReturn.ERROR

        try:
            metadata_raw = bytes(map_info.data).decode("utf-8", errors="replace")
        finally:
            buffer.unmap(map_info)

        metadata_time = datetime.now(timezone.utc).isoformat()
        metadata_text = metadata_raw.rstrip("\x00\r\n\t ")
        metadata_json = None
        parse_error = None
        detection_summary = None

        events = []
        try:
            metadata_json = json.loads(metadata_text)
            detection_summary = self._summarize_detection_metadata(metadata_json)
            events = self.parse_detection_events(metadata_json, metadata_raw)
        except json.JSONDecodeError as exc:
            parse_error = f"JSON parse error at char {exc.pos}: {exc.msg}"
        except Exception as exc:
            parse_error = f"Metadata event parse failed: {exc}"

        with self._state_lock:
            self.metadata_count += 1
            self.latest_metadata_raw = metadata_raw
            self.last_metadata_time = metadata_time
            self.metadata_parse_error = parse_error
            if metadata_json is not None:
                self.latest_metadata_json = metadata_json
                self.last_detection_summary = detection_summary
            else:
                self.latest_metadata_json = None
                self.last_detection_summary = None
            metadata_count = self.metadata_count

        for event in events[: self.max_events_per_metadata]:
            self.maybe_insert_detection_event(event, metadata_raw)

        if metadata_count % 100 == 0:
            print(f"Got metadata count={metadata_count} size={len(metadata_raw)}")

        return Gst.FlowReturn.OK

    def parse_detection_events(self, metadata_json, raw_metadata):
        del raw_metadata
        frame_size = self._get_latest_jpeg_dimensions()
        events = []
        for detection in self._iter_detection_dicts(metadata_json):
            event = self._normalize_detection_event(detection, frame_size)
            if event:
                events.append(event)
        return events

    def save_snapshot(self, event):
        if not self.enable_snapshot:
            return None

        with self.frame_lock:
            jpeg_bytes = self.latest_jpeg

        if jpeg_bytes is None:
            return None

        class_name = event.get("class_name") or "unknown"
        safe_class = re.sub(r"[^A-Za-z0-9_-]+", "_", class_name).strip("_")
        if not safe_class:
            safe_class = "unknown"

        try:
            self.snapshot_dir.mkdir(parents=True, exist_ok=True)
            if all(event.get(key) is not None for key in ("x", "y", "width", "height")):
                filename = f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}_{safe_class}.svg"
                path = self.snapshot_dir / filename
                path.write_text(self._build_snapshot_svg(jpeg_bytes, event), encoding="utf-8")
            else:
                filename = f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}_{safe_class}.jpg"
                path = self.snapshot_dir / filename
                path.write_bytes(jpeg_bytes)
            return self._relative_project_path(path)
        except Exception as exc:
            with self._state_lock:
                self.last_event_error = f"Snapshot write failed: {exc}"
            return None

    def _build_snapshot_svg(self, jpeg_bytes, event):
        dimensions = self._parse_jpeg_dimensions(jpeg_bytes)
        if dimensions:
            image_width, image_height = dimensions
        else:
            image_width = max(1, int((event.get("x") or 0) + (event.get("width") or 960)))
            image_height = max(1, int((event.get("y") or 0) + (event.get("height") or 540)))

        x = max(0, int(event.get("x") or 0))
        y = max(0, int(event.get("y") or 0))
        width = max(1, int(event.get("width") or 1))
        height = max(1, int(event.get("height") or 1))
        label = html.escape(str(event.get("class_name") or "unknown"))
        confidence = event.get("confidence")
        if confidence is not None:
            try:
                label = f"{label} {float(confidence):.1f}"
            except (TypeError, ValueError):
                pass

        encoded = base64.b64encode(jpeg_bytes).decode("ascii")
        label_y = max(14, y - 6)
        label_width = max(80, min(image_width - x, len(label) * 9 + 14))
        label_top = max(0, label_y - 18)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{image_width}" height="{image_height}" '
            f'viewBox="0 0 {image_width} {image_height}">\n'
            f'  <image href="data:image/jpeg;base64,{encoded}" width="{image_width}" height="{image_height}"/>\n'
            f'  <rect x="{x}" y="{y}" width="{width}" height="{height}" fill="none" stroke="#ff2f2f" stroke-width="4"/>\n'
            f'  <rect x="{x}" y="{label_top}" width="{label_width}" height="20" fill="#ff2f2f"/>\n'
            f'  <text x="{x + 6}" y="{label_y}" fill="#ffffff" font-family="Arial, sans-serif" '
            f'font-size="14" font-weight="700">{label}</text>\n'
            '</svg>\n'
        )

    def maybe_insert_detection_event(self, event, raw_metadata):
        class_name = event.get("class_name") or "unknown"
        now = time.time()
        with self._state_lock:
            last_time = self.last_event_by_class.get(class_name)
            if last_time is not None and now - last_time < self.event_cooldown_seconds:
                return False
            self.last_event_by_class[class_name] = now

        snapshot_path = self.save_snapshot(event)

        if not self.enable_event_db:
            with self._state_lock:
                self.event_count += 1
                self.last_event_time = datetime.now(timezone.utc).isoformat()
                self.last_event_class = class_name
                self.last_event_snapshot = snapshot_path
            return True

        try:
            insert_detection_event(
                class_name=class_name,
                confidence=event.get("confidence"),
                x=event.get("x"),
                y=event.get("y"),
                width=event.get("width"),
                height=event.get("height"),
                snapshot_path=snapshot_path,
                raw_metadata=raw_metadata,
                db_path=self.db_path,
            )
            with self._state_lock:
                self.event_count += 1
                self.last_event_time = datetime.now(timezone.utc).isoformat()
                self.last_event_class = class_name
                self.last_event_snapshot = snapshot_path
                self.last_event_error = None
            return True
        except Exception as exc:
            with self._state_lock:
                self.last_event_error = f"DB insert failed: {exc}"
            return False

    def get_event_status(self):
        with self._state_lock:
            return {
                "event_count": self.event_count,
                "last_event_time": self.last_event_time,
                "last_event_class": self.last_event_class,
                "last_event_snapshot": self.last_event_snapshot,
                "last_event_error": self.last_event_error,
            }

    def _iter_detection_dicts(self, value):
        detection_keys = ("object_detection", "objects", "detections", "results", "predictions")
        if isinstance(value, dict):
            yielded_from_key = False
            for key in detection_keys:
                item = value.get(key)
                if isinstance(item, list):
                    yielded_from_key = True
                    for detection in item:
                        if isinstance(detection, dict):
                            yield detection
            for key, item in value.items():
                if key in detection_keys and yielded_from_key:
                    continue
                if isinstance(item, (dict, list)):
                    yield from self._iter_detection_dicts(item)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    if self._looks_like_detection(item):
                        yield item
                    else:
                        yield from self._iter_detection_dicts(item)

    def _looks_like_detection(self, value):
        detection_keys = {
            "label",
            "class",
            "class_name",
            "name",
            "confidence",
            "score",
            "probability",
            "bbox",
            "box",
            "rectangle",
            "x",
            "y",
            "width",
            "height",
        }
        return bool(detection_keys.intersection(value.keys()))

    def _normalize_detection_event(self, detection, frame_size):
        class_name = (
            detection.get("class_name")
            or detection.get("label")
            or detection.get("class")
            or detection.get("name")
            or "unknown"
        )
        confidence = self._to_float(
            detection.get("confidence")
            if detection.get("confidence") is not None
            else detection.get("score")
            if detection.get("score") is not None
            else detection.get("probability")
        )
        bbox = self._extract_bbox(detection)
        x = y = width = height = None
        if bbox:
            x, y, width, height = self._normalize_bbox_values(bbox, frame_size)
        return {
            "class_name": str(class_name) if class_name is not None else "unknown",
            "confidence": confidence,
            "x": x,
            "y": y,
            "width": width,
            "height": height,
        }

    def _extract_bbox(self, detection):
        for key in ("bbox", "box", "rectangle"):
            value = detection.get(key)
            if isinstance(value, dict):
                return (
                    value.get("x"),
                    value.get("y"),
                    value.get("width") if value.get("width") is not None else value.get("w"),
                    value.get("height") if value.get("height") is not None else value.get("h"),
                )
            if isinstance(value, (list, tuple)) and len(value) >= 4:
                return value[:4]
        if all(key in detection for key in ("x", "y", "width", "height")):
            return (detection.get("x"), detection.get("y"), detection.get("width"), detection.get("height"))
        return None

    def _normalize_bbox_values(self, bbox, frame_size):
        values = [self._to_float(value) for value in bbox]
        if any(value is None for value in values):
            return (None, None, None, None)

        x, y, width, height = values
        if all(0.0 <= value <= 1.0 for value in values):
            if frame_size:
                frame_width, frame_height = frame_size
                return (
                    int(round(x * frame_width)),
                    int(round(y * frame_height)),
                    int(round(width * frame_width)),
                    int(round(height * frame_height)),
                )
            return tuple(int(round(value * 100)) for value in values)
        return tuple(int(round(value)) for value in values)

    def _to_float(self, value):
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _get_latest_jpeg_dimensions(self):
        with self.frame_lock:
            jpeg_bytes = self.latest_jpeg
        if not jpeg_bytes:
            return None
        return self._parse_jpeg_dimensions(jpeg_bytes)

    def _parse_jpeg_dimensions(self, jpeg_bytes):
        if len(jpeg_bytes) < 4 or jpeg_bytes[:2] != b"\xff\xd8":
            return None
        index = 2
        while index + 9 < len(jpeg_bytes):
            if jpeg_bytes[index] != 0xFF:
                index += 1
                continue
            marker = jpeg_bytes[index + 1]
            index += 2
            if marker in (0xD8, 0xD9):
                continue
            if marker == 0xDA or index + 2 > len(jpeg_bytes):
                break
            segment_length = int.from_bytes(jpeg_bytes[index : index + 2], "big")
            if segment_length < 2 or index + segment_length > len(jpeg_bytes):
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                height = int.from_bytes(jpeg_bytes[index + 3 : index + 5], "big")
                width = int.from_bytes(jpeg_bytes[index + 5 : index + 7], "big")
                return (width, height)
            index += segment_length
        return None

    def _truncate_text(self, value, limit=2000):
        if value is None:
            return None
        text = str(value)
        if len(text) <= limit:
            return text
        return text[:limit] + f"... <truncated {len(text) - limit} chars>"

    def _make_json_safe(self, value, depth=0):
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if depth >= 6:
            return self._truncate_text(value, limit=300)
        if isinstance(value, dict):
            return {
                str(key): self._make_json_safe(val, depth + 1)
                for key, val in list(value.items())[:40]
            }
        if isinstance(value, (list, tuple)):
            safe_values = [self._make_json_safe(item, depth + 1) for item in value[:40]]
            if len(value) > 40:
                safe_values.append(f"... <truncated {len(value) - 40} items>")
            return safe_values
        return self._truncate_text(value, limit=300)

    def _summarize_detection_metadata(self, metadata):
        detections = self._find_detection_list(metadata)
        if detections is None:
            timestamp = self._find_metadata_timestamp(metadata)
            if timestamp:
                return f"metadata received, timestamp={timestamp}"
            return "metadata received"

        labels = []
        for detection in detections[:5]:
            if not isinstance(detection, dict):
                continue
            label = (
                detection.get("label")
                or detection.get("class")
                or detection.get("class_name")
                or detection.get("name")
            )
            confidence = (
                detection.get("confidence")
                or detection.get("score")
                or detection.get("probability")
            )
            if label is None:
                continue
            if isinstance(confidence, (int, float)):
                labels.append(f"{label} {confidence:.2f}")
            else:
                labels.append(str(label))

        summary = f"{len(detections)} detections"
        if labels:
            summary += ": " + ", ".join(labels)
        return summary

    def _find_metadata_timestamp(self, value):
        if isinstance(value, dict):
            timestamp = value.get("timestamp")
            if timestamp is not None:
                return timestamp
            for item in value.values():
                found = self._find_metadata_timestamp(item)
                if found is not None:
                    return found
        elif isinstance(value, list):
            for item in value:
                found = self._find_metadata_timestamp(item)
                if found is not None:
                    return found
        return None

    def _find_detection_list(self, value):
        if isinstance(value, dict):
            for key in ("object_detection", "detections", "objects", "results", "predictions"):
                item = value.get(key)
                if isinstance(item, list):
                    return item
            for item in value.values():
                found = self._find_detection_list(item)
                if found is not None:
                    return found
        elif isinstance(value, list):
            if all(isinstance(item, dict) for item in value):
                return value
            for item in value:
                found = self._find_detection_list(item)
                if found is not None:
                    return found
        return None

    def _on_bus_message(self, _bus, message, loop):
        message_type = message.type
        if message_type == Gst.MessageType.EOS:
            with self._state_lock:
                self.pipeline_state = "EOS"
            print("GStreamer EOS received")
            loop.quit()
        elif message_type == Gst.MessageType.ERROR:
            error, debug_info = message.parse_error()
            error_message = error.message
            if debug_info:
                error_message = f"{error.message}; debug: {debug_info}"
            with self._state_lock:
                self.last_error_message = error_message
                self.pipeline_state = "ERROR"
            print("GStreamer ERROR:", message.src.get_name(), error.message)
            if debug_info:
                print("GStreamer debug info:", debug_info)
            loop.quit()
        elif message_type == Gst.MessageType.STATE_CHANGED and message.src == self.pipeline:
            _old_state, new_state, _pending_state = message.parse_state_changed()
            with self._state_lock:
                self.pipeline_state = Gst.Element.state_get_name(new_state)
        return True

    def _setup_wayland_environment(self):
        if "XDG_RUNTIME_DIR" not in os.environ:
            os.environ["XDG_RUNTIME_DIR"] = "/dev/socket/weston"
        if "WAYLAND_DISPLAY" not in os.environ:
            os.environ["WAYLAND_DISPLAY"] = "wayland-1"
