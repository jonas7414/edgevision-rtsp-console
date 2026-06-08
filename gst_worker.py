#!/usr/bin/env python3

import base64
from collections import deque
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

from config_manager import get_active_mode_profile, normalize_config, validate_active_mode
from db import init_db, insert_detection_event


_GST_INIT_LOCK = threading.Lock()
_GST_INITIALIZED = False


def _ensure_gst_initialized():
    global _GST_INITIALIZED
    with _GST_INIT_LOCK:
        if not _GST_INITIALIZED:
            Gst.init(None)
            _GST_INITIALIZED = True


def _prop(value):
    text = str(value).replace('"', '\\"')
    return f'"{text}"'


def _settings(confidence):
    if confidence in (None, ""):
        return None
    return _prop("{" + f'"confidence": {float(confidence):.1f}' + "}")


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
        self.frame_timestamps = deque(maxlen=90)
        self.preview_fps = 0.0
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
        self.last_snapshot_by_key = {}
        self.pipeline_description = None
        self.bus_messages = []
        self.last_bus_message = None
        self.effective_rtsp_protocol = None
        self.auto_restart_count = 0
        self.last_restart_reason = None
        self.last_restart_time = None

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
        self.active_profile = get_active_mode_profile(self.config)
        self.source = self.config.get("source", {})
        self.enable_event_db = bool(self.config.get("enable_event_db", True))
        self.enable_snapshot = bool(self.config.get("enable_snapshot", True))
        self.db_path = self._resolve_project_path(self.config.get("db_path", "events.db"))
        self.snapshot_dir_config = self.config.get("snapshot_dir", "static/snapshots")
        self.snapshot_dir = self._resolve_project_path(self.snapshot_dir_config)
        self.event_cooldown_seconds = float(self.config.get("event_cooldown_seconds", 2.0))
        self.snapshot_interval_seconds = float(self.config.get("snapshot_interval_seconds", self.event_cooldown_seconds))
        self.max_events_per_metadata = int(self.config.get("max_events_per_metadata", 20))
        self.auto_restart = self.config.get("auto_restart", {})

    def update_config(self, config):
        with self._state_lock:
            self._apply_config(config)
            self._refresh_model_status()

    def _refresh_model_status(self):
        self.active_model_id = self.active_profile.get("mode_id")
        self.active_model_name = self.active_profile.get("display_name")
        self.model_path = self.active_profile.get("model_path")
        self.label_path = self.active_profile.get("label_path")
        self.detection_module = self.active_profile.get("module")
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
        ok, error = validate_active_mode(self.config, check_files=True)
        safety_error = None if ok else error
        if ok:
            safety_error = self._runtime_safety_error()
        with self._state_lock:
            if safety_error:
                self.model_switch_error = safety_error
                self.last_error_message = safety_error
                self.pipeline_state = "ERROR"
                self._record_bus_message_locked("error", "CONFIG_ERROR", "worker", safety_error)
                return False
            self.model_switch_error = None
            if self._running:
                return True
            self.thread = threading.Thread(target=self._run_pipeline, name="gst-worker", daemon=True)
            self._running = True
            self.thread.start()
            return True

    def _runtime_safety_error(self):
        if self.source.get("type") != "rtsp":
            return None
        protocol = str(self.source.get("rtsp_protocol", "tcp")).strip().lower()
        if protocol != "udp":
            return None
        unsafe_modes = {"POSE_DETECTION", "SEGMENTATION", "MONO_DEPTH", "PARALLEL"}
        mode_id = self.active_profile.get("mode_id")
        if mode_id not in unsafe_modes:
            return None
        return (
            f"RTSP UDP is blocked for {mode_id}: the Qualcomm heavy pipeline can crash in native "
            "GStreamer/QNN plugins before Python can catch an error. Select TCP for this mode, "
            "or switch to a lighter mode before testing UDP."
        )

    def stop(self):
        with self._state_lock:
            pipeline = self.pipeline
            loop = self.loop
            thread = self.thread

        if pipeline:
            pipeline.set_state(Gst.State.NULL)
        if loop and loop.is_running():
            GLib.idle_add(loop.quit)

        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)

        with self.frame_condition:
            self.latest_jpeg = None
            self.latest_jpeg_sequence += 1
            self.frame_condition.notify_all()

        with self._state_lock:
            self.pipeline = None
            self.loop = None
            self.bus = None
            self.thread = None
            self._running = False
            if self.pipeline_state != "ERROR":
                self.pipeline_state = "STOPPED"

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
            frame_age_seconds = None
            if self.last_frame_time:
                try:
                    frame_age_seconds = max(
                        0.0,
                        (datetime.now(timezone.utc) - datetime.fromisoformat(self.last_frame_time)).total_seconds(),
                    )
                except ValueError:
                    frame_age_seconds = None
            return {
                "running": self._running,
                "pipeline_state": self.pipeline_state,
                "frame_count": self.frame_count,
                "preview_fps": round(self.preview_fps, 2),
                "latest_frame_size": self.latest_frame_size,
                "last_frame_time": self.last_frame_time,
                "frame_age_seconds": frame_age_seconds,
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
                "active_mode": self.active_model_id,
                "active_model_id": self.active_model_id,
                "active_model_name": self.active_model_name,
                "model_path": self.model_path,
                "label_path": self.label_path,
                "detection_module": self.detection_module,
                "confidence_threshold": self.confidence_threshold,
                "source": self.source,
                "effective_rtsp_protocol": self.effective_rtsp_protocol,
                "preview_fps_config": self.config.get("preview_fps", {}),
                "enable_event_db": self.enable_event_db,
                "enable_wayland_display": self.config.get("enable_wayland_display", True),
                "enable_snapshot": self.enable_snapshot,
                "active_mode_snapshot_enabled": self._active_mode_snapshot_enabled(),
                "snapshot_interval_seconds": self.snapshot_interval_seconds,
                "model_switch_error": self.model_switch_error,
                "pipeline_description": self._truncate_text(self.pipeline_description, 4000),
                "last_bus_message": self._make_json_safe(self.last_bus_message),
                "bus_messages": self._make_json_safe(self.bus_messages[-50:]),
                "auto_restart": self._make_json_safe(self.auto_restart),
                "auto_restart_count": self.auto_restart_count,
                "last_restart_reason": self.last_restart_reason,
                "last_restart_time": self.last_restart_time,
            }

    def _run_pipeline(self):
        restart_count = 0
        while True:
            pipeline = None
            loop = None
            bus = None
            restart_source = False
            try:
                description = self._build_pipeline_description()
                pipeline = Gst.parse_launch(description)
                if not pipeline:
                    raise RuntimeError("Failed to create GStreamer pipeline")
                self._connect_sinks(pipeline)

                loop = GLib.MainLoop()
                bus = pipeline.get_bus()
                bus.add_signal_watch()
                bus.connect("message", self._on_bus_message, loop)

                with self._state_lock:
                    self.pipeline = pipeline
                    self.loop = loop
                    self.bus = bus
                    if restart_count == 0:
                        self.frame_count = 0
                        self.frame_timestamps.clear()
                        self.preview_fps = 0.0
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
                        self.last_snapshot_by_key = {}
                        self.bus_messages = []
                        self.last_bus_message = None
                        self.auto_restart_count = 0
                        self.last_restart_reason = None
                        self.last_restart_time = None
                    self.last_error_message = None
                    self.pipeline_state = "STARTING" if restart_count == 0 else "RECONNECTING"
                    self.pipeline_description = description
                    if restart_count:
                        self._record_bus_message_locked(
                            "info",
                            "RESTART",
                            "worker",
                            f"Restarting live pipeline after {self.last_restart_reason or 'source interruption'}, attempt {restart_count}",
                        )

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
                with self._state_lock:
                    restart_source, restart_reason = self._should_restart_pipeline_locked(restart_count)
                    self.pipeline = None
                    self.loop = None
                    self.bus = None
                    if restart_source:
                        restart_count += 1
                        self.auto_restart_count = restart_count
                        self.last_restart_reason = restart_reason
                        self.last_restart_time = datetime.now(timezone.utc).isoformat()
                        self.pipeline_state = "RECONNECTING"
                        self._record_bus_message_locked(
                            "warning",
                            "RECONNECTING",
                            "worker",
                            f"{restart_reason}; reconnecting attempt {restart_count}",
                        )
                    else:
                        self._running = False
                        if self.pipeline_state not in ("ERROR", "EOS"):
                            self.pipeline_state = "STOPPED"

                if restart_source:
                    time.sleep(self._restart_delay_seconds(restart_count))
                    continue

                with self.frame_condition:
                    self.latest_jpeg = None
                    self.latest_jpeg_sequence += 1
                    self.frame_condition.notify_all()
                break

    def _restart_delay_seconds(self, restart_count):
        initial = float(self.auto_restart.get("initial_delay_seconds", 1.0))
        max_delay = float(self.auto_restart.get("max_delay_seconds", 10.0))
        if max_delay < initial:
            max_delay = initial
        return min(max_delay, initial * max(1, restart_count))

    def _should_restart_pipeline_locked(self, restart_count):
        if not self._running:
            return False, None
        source_type = self.source.get("type")
        video_should_loop = source_type == "video" and bool(self.source.get("video_loop", True))
        if self.pipeline_state == "EOS":
            if video_should_loop:
                return True, "Source reached EOS"
            if source_type in ("rtsp", "camera") and self._auto_restart_allowed_locked(restart_count):
                return True, "Source reached EOS"
            return False, None
        if self.pipeline_state != "ERROR":
            return False, None
        if not self._auto_restart_allowed_locked(restart_count):
            return False, None
        if not self._is_recoverable_source_error_locked(source_type):
            return False, None
        return True, "Recoverable source error"

    def _auto_restart_allowed_locked(self, restart_count):
        if not bool(self.auto_restart.get("enabled", True)):
            return False
        max_attempts = int(self.auto_restart.get("max_attempts", 0) or 0)
        return not (max_attempts and restart_count >= max_attempts)

    def _is_recoverable_source_error_locked(self, source_type):
        if source_type not in ("rtsp", "camera"):
            return False
        message = self.last_bus_message or {}
        source = str(message.get("source") or "").lower()
        text = " ".join(
            str(message.get(key) or "")
            for key in ("message", "debug")
        ).lower()
        if source_type == "rtsp":
            if "rtspsrc" in source or "rtspsrc" in text:
                return True
            return any(token in text for token in (
                "could not read from resource",
                "could not receive message",
                "parse error",
                "connection",
                "timeout",
            ))
        if source_type == "camera":
            if any(token in source for token in ("qtiqmmfsrc", "v4l2src", "camera")):
                return True
            return any(token in text for token in ("camera", "device", "resource"))
        return False


    def _connect_sinks(self, pipeline):
        appsink = pipeline.get_by_name("appsink")
        if appsink:
            appsink.connect("new-sample", self._on_new_sample)
        metadata_appsink = pipeline.get_by_name("metadata_appsink")
        if metadata_appsink:
            metadata_appsink.connect("new-sample", self._on_metadata_sample)
        self._configure_pose_roi_split(pipeline)

    def _configure_pose_roi_split(self, pipeline):
        for split_name in ("pose_roisplit", "parallel_pose_roisplit"):
            roi_split = pipeline.get_by_name(split_name)
            if not roi_split:
                continue
            for pad_name in ("src_0", "src_1"):
                pad = roi_split.get_static_pad(pad_name)
                if pad:
                    Gst.util_set_object_arg(pad, "mode", "single-roi-meta")


    def _build_pipeline_description(self):
        mode = self.active_profile.get("mode_id")
        source = self._source_launch()
        if mode == "OBJECT_DETECTION":
            return self._detection_launch(source)
        if mode == "CLASSIFICATION":
            return self._classification_launch(source)
        if mode == "SEGMENTATION":
            return self._segmentation_launch(source)
        if mode == "MONO_DEPTH":
            return self._mono_depth_launch(source)
        if mode == "POSE_DETECTION":
            return self._pose_launch(source)
        if mode == "PARALLEL":
            return self._parallel_launch(source)
        raise RuntimeError(f"Unsupported mode: {mode}")

    def _source_launch(self):
        source_type = self.source.get("type")
        if source_type == "video":
            video_path = self._resolve_project_path(self.source.get("video_path", ""))
            return (
                f"filesrc location={_prop(video_path)} ! qtdemux ! queue ! "
                "h264parse config-interval=1 ! "
                "v4l2h264dec capture-io-mode=dmabuf output-io-mode=dmabuf ! "
                "video/x-raw,format=NV12 ! identity sync=true ! queue ! tee name=split"
            )
        if source_type == "camera":
            camera_id = int(self.source.get("camera_id", 0))
            width = int(self.source.get("camera_width", 1280))
            height = int(self.source.get("camera_height", 720))
            framerate = self.source.get("camera_framerate", "30/1")
            return (
                f"qtiqmmfsrc camera={camera_id} ! "
                f"video/x-raw,format=NV12,width={width},height={height},framerate={framerate} ! "
                "queue ! tee name=split"
            )
        latency = int(self.source.get("rtsp_latency", 100))
        protocol = str(self.source.get("rtsp_protocol", "tcp")).strip().lower()
        if protocol not in ("tcp", "udp"):
            protocol = "tcp"
        with self._state_lock:
            self.effective_rtsp_protocol = protocol
        rtsp_protocol = f" protocols={protocol}"
        return (
            f"rtspsrc location={_prop(self.source.get('rtsp_url', ''))}{rtsp_protocol} latency={latency} ! queue ! "
            "rtph264depay ! h264parse config-interval=1 ! "
            "v4l2h264dec capture-io-mode=dmabuf output-io-mode=dmabuf ! "
            "video/x-raw,format=NV12 ! queue ! tee name=split"
        )

    def _delegate_launch(self, model_path):
        return (
            "qtimltflite delegate=external external-delegate-path=libQnnTFLiteDelegate.so "
            "external-delegate-options=\"QNNExternalDelegate,backend_type=htp,htp_device_id=(string)0,htp_performance_mode=(string)2,htp_precision=(string)1;\" "
            f"model={_prop(model_path)}"
        )

    def _inference_queue(self):
        mode_id = self.active_profile.get("mode_id")
        source_type = self.source.get("type")
        if mode_id == "POSE_DETECTION" and source_type == "video":
            return "queue max-size-buffers=6 max-size-bytes=0 max-size-time=0"
        if source_type in ("rtsp", "camera") or mode_id in ("POSE_DETECTION", "SEGMENTATION", "MONO_DEPTH", "PARALLEL"):
            return "queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0"
        return "queue"

    def _pose_output_queue(self):
        if self.source.get("type") == "video":
            return "queue max-size-buffers=4 max-size-bytes=0 max-size-time=0"
        return "queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0"

    def _postprocess_launch(self, profile, name="postproc"):
        parts = [f"qtimlpostprocess name={name}"]
        settings_value = profile.get("settings_path") or _settings(profile.get("confidence_threshold"))
        if settings_value:
            parts.append(f"settings={settings_value}")
        if profile.get("results") not in (None, ""):
            parts.append(f"results={int(profile.get('results'))}")
        parts.append(f"module={profile.get('module')}")
        parts.append(f"labels={_prop(profile.get('label_path'))}")
        return " ".join(parts)

    def _preview_framerate(self):
        if self.active_profile.get("mode_id") in ("POSE_DETECTION", "SEGMENTATION", "MONO_DEPTH", "PARALLEL"):
            return "3/1"
        return "8/1"

    def _preview_sleep_time_us(self):
        preview_config = self.config.get("preview_fps", {}) or {}
        mode_id = self.active_profile.get("mode_id")
        heavy_mode = mode_id in ("POSE_DETECTION", "SEGMENTATION", "MONO_DEPTH", "PARALLEL")
        if heavy_mode:
            value = preview_config.get("heavy", 5)
        elif self.source.get("type") == "video":
            value = preview_config.get("video", 20)
        else:
            value = preview_config.get("rtsp", 12)
        try:
            fps = max(1.0, float(value))
        except (TypeError, ValueError):
            fps = 5.0 if heavy_mode else 12.0
        return max(0, int(round(1000000.0 / fps)))

    def _flask_preview_launch(self):
        return (
            "qtivtransform ! video/x-raw,format=BGRA ! videoconvert ! video/x-raw,format=BGR ! "
            f"identity sleep-time={self._preview_sleep_time_us()} signal-handoffs=false ! "
            "jpegenc ! appsink name=appsink emit-signals=true sync=false max-buffers=1 drop=true"
        )

    def _display_launch(self):
        branches = ["tee name=displaytee"]
        if self.config.get("enable_wayland_display", True):
            branches.append(
                "displaytee. ! queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0 ! "
                "waylandsink name=display sync=false fullscreen=true"
            )
        else:
            branches.append(
                "displaytee. ! queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0 ! "
                "fakesink sync=false"
            )
        if self.config.get("enable_flask_stream", True) and self.active_profile.get("mode_id") not in ("POSE_DETECTION", "SEGMENTATION", "MONO_DEPTH", "PARALLEL"):
            branches.append(
                "displaytee. ! queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0 ! "
                + self._flask_preview_launch()
            )
        return " ".join(branches)

    def _heavy_display_launch(self):
        branches = ["tee name=displaytee"]
        use_wayland = self.config.get("enable_wayland_display", True) and self.source.get("type") != "video"
        if use_wayland:
            branches.append(
                "displaytee. ! queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0 ! "
                "waylandsink name=display sync=false fullscreen=true"
            )
        elif not self.config.get("enable_flask_stream", True):
            branches.append(
                "displaytee. ! queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0 ! "
                "fakesink sync=false"
            )
        if self.config.get("enable_flask_stream", True):
            branches.append(
                "displaytee. ! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 ! "
                + self._flask_preview_launch()
            )
        return " ".join(branches)

    def _composer_live_options(self):
        if self.source.get("type") != "video":
            return ""
        return "force-live=true latency=200000000"

    def _video_clock_branch(self):
        if self.source.get("type") != "video":
            return ""
        if self.active_profile.get("mode_id") == "POSE_DETECTION":
            return ""
        return "split. ! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 ! fakesink sync=true"

    def _source_preview_launch(self):
        if not self.config.get("enable_flask_stream", True):
            return ""
        return (
            "split. ! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 ! "
            + self._flask_preview_launch()
        )

    def _detection_launch(self, source):
        profile = self.active_profile
        return " ".join([
            source,
            "split. ! queue ! qtimetamux name=metamux ! tee name=postmeta",
            "split. !", self._inference_queue(), "! qtimlvconverter ! queue !", self._delegate_launch(profile["model_path"]), "! queue !",
            self._postprocess_launch(profile, "detection"), "! text/x-raw ! queue ! metamux.",
            "postmeta. ! queue leaky=downstream max-size-buffers=2 ! qtimlmetaparser module=json ! appsink name=metadata_appsink emit-signals=true sync=false max-buffers=1 drop=true",
            "postmeta. ! queue ! qtivoverlay engine=gles !", self._display_launch(),
        ])

    def _classification_launch(self, source):
        profile = self.active_profile
        return " ".join([
            source,
            "split. ! queue ! qtimetamux name=metamux ! qtivoverlay engine=gles !", self._display_launch(),
            "split. !", self._inference_queue(), "! qtimlvconverter ! queue !", self._delegate_launch(profile["model_path"]), "! queue !",
            self._postprocess_launch(profile, "classification"), "! text/x-raw ! queue ! metamux.",
        ])

    def _segmentation_launch(self, source):
        profile = self.active_profile
        return " ".join([
            source,
            self._video_clock_branch(),
            "split. !", self._inference_queue(), "! qtivcomposer name=composer background=0 sink_0::position=\"<0, 0>\" sink_0::dimensions=\"<1280, 720>\" sink_1::position=\"<0, 0>\" sink_1::dimensions=\"<1280, 720>\" sink_1::alpha=0.25",
            "composer. ! queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0 !", self._heavy_display_launch(),
            "split. !", self._inference_queue(), "! qtimlvconverter ! queue !", self._delegate_launch(profile["model_path"]), "! queue !",
            self._postprocess_launch(profile, "segmentation"), "! video/x-raw,format=BGRA,width=256,height=144 ! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 ! composer.",
        ])

    def _mono_depth_launch(self, source):
        profile = self.active_profile
        return " ".join([
            source,
            self._video_clock_branch(),
            "split. !", self._inference_queue(), "! qtimlvconverter image-disposition=stretch ! queue !",
            self._delegate_launch(profile["model_path"]), "! queue !",
            self._postprocess_launch(profile, "monodepth"), "! video/x-raw,format=BGRA,width=256,height=256 !",
            "queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 !",
            "qtivtransform ! video/x-raw,format=BGRA,width=1280,height=720 !",
            self._heavy_display_launch(),
        ])

    def _pose_launch(self, source):
        pose_profile = self.active_profile
        object_profile = self.config.get("modes", {}).get("OBJECT_DETECTION", {})
        detection_settings = _settings(object_profile.get("confidence_threshold") or 75.0)
        detection_post = " ".join([
            "qtimlpostprocess name=pose_person_detection",
            f"settings={detection_settings}",
            "results=2",
            f"module={object_profile.get("module", "yolov8")}",
            f"labels={_prop(object_profile.get("label_path", "/etc/labels/yolox.json"))}",
        ])
        return " ".join([
            source,
            self._video_clock_branch(),
            "split. ! queue ! qtimetamux name=pose_metamux0 ! queue ! tee name=pose_meta0",
            "split. !", self._inference_queue(), "! qtimlvconverter mode=image-batch-non-cumulative ! queue !",
            self._delegate_launch(object_profile.get("model_path", "/etc/models/yolox_quantized.tflite")), "! queue !",
            detection_post, "! text/x-raw ! queue ! pose_metamux0.",
            "pose_meta0. ! queue ! qtimetamux name=pose_metamux1 ! queue ! tee name=pose_meta1",
            "pose_meta0. !", self._inference_queue(), "! qtimlvconverter mode=roi-batch-cumulative image-disposition=centre ! queue !",
            self._delegate_launch(pose_profile["model_path"]), "! queue !",
            self._postprocess_launch(pose_profile, "pose"), "! text/x-raw ! queue ! pose_metamux1.",
            "pose_meta1. ! queue ! qtivcomposer name=composer background=0 sink_0::position=\"<0, 0>\" sink_0::dimensions=\"<1280, 720>\" sink_1::position=\"<0, 0>\" sink_1::dimensions=\"<240, 480>\" sink_2::position=\"<1040, 0>\" sink_2::dimensions=\"<240, 480>\" ! queue ! qtivoverlay engine=gles !",
            self._heavy_display_launch(),
            "pose_meta1. ! queue ! qtivsplit name=pose_roisplit",
            "pose_roisplit. ! video/x-raw,format=RGBA,width=240,height=480 ! queue ! composer.",
            "pose_roisplit. ! video/x-raw,format=RGBA,width=240,height=480 ! queue ! composer.",
        ])

    def _parallel_postprocess_launch(self, profile, index):
        post_profile = {
            "label_path": profile.get("label_path"),
            "module": profile.get("module"),
            "confidence_threshold": profile.get("confidence_threshold"),
            "results": profile.get("results"),
            "settings_path": profile.get("settings_path"),
        }
        return self._postprocess_launch(post_profile, f"postproc_{index}")

    def _parallel_launch(self, source):
        profile = self.active_profile
        object_profile = profile["object_detection"]
        classification_profile = profile["classification"]
        segmentation_profile = profile["segmentation"]
        depth_profile = profile["mono_depth"]
        composer = " ".join(filter(None, [
            "qtivcomposer name=composer background=0",
            self._composer_live_options(),
            'sink_0::position="<0, 0>" sink_0::dimensions="<960, 540>" '
            'sink_1::position="<0, 0>" sink_1::dimensions="<960, 540>" '
            'sink_2::position="<960, 0>" sink_2::dimensions="<960, 540>" '
            'sink_3::position="<990, 45>" sink_3::dimensions="<320, 180>" '
            'sink_4::position="<0, 540>" sink_4::dimensions="<960, 540>" '
            'sink_5::position="<0, 540>" sink_5::dimensions="<960, 540>" sink_5::alpha=0.25 '
            'sink_6::position="<960, 540>" sink_6::dimensions="<960, 540>"',
        ]))
        return " ".join([
            source,
            self._video_clock_branch(),
            composer,
            "composer. ! queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0 ! qtivoverlay engine=gles !", self._heavy_display_launch(),
            "split. !", self._inference_queue(), "! composer.",
            "split. !", self._inference_queue(), "! qtimlvconverter ! queue !", self._delegate_launch(object_profile["model_path"]), "! queue !",
            self._parallel_postprocess_launch(object_profile, 0), "! video/x-raw,format=BGRA,width=640,height=360 ! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 ! composer.",
            "split. !", self._inference_queue(), "! composer.",
            "split. !", self._inference_queue(), "! qtimlvconverter ! queue !", self._delegate_launch(classification_profile["model_path"]), "! queue !",
            self._parallel_postprocess_launch(classification_profile, 1), "! video/x-raw,format=BGRA,width=640,height=360 ! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 ! composer.",
            "split. !", self._inference_queue(), "! composer.",
            "split. !", self._inference_queue(), "! qtimlvconverter ! queue !", self._delegate_launch(segmentation_profile["model_path"]), "! queue !",
            self._parallel_postprocess_launch(segmentation_profile, 2), "! video/x-raw,format=BGRA,width=256,height=144 ! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 ! composer.",
            "split. !", self._inference_queue(), "! qtimlvconverter image-disposition=stretch ! queue !", self._delegate_launch(depth_profile["model_path"]), "! queue !",
            self._parallel_postprocess_launch(depth_profile, 3), "! video/x-raw,format=BGRA,width=256,height=256 ! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 ! composer.",
        ])

    def _on_new_sample(self, sink):
        sample = sink.emit("pull-sample")
        if not sample:
            return Gst.FlowReturn.ERROR
        buffer = sample.get_buffer()
        if not buffer:
            return Gst.FlowReturn.ERROR
        jpeg_bytes = buffer.extract_dup(0, buffer.get_size())
        frame_time = datetime.now(timezone.utc).isoformat()
        sample_time = time.monotonic()
        with self.frame_condition:
            self.latest_jpeg = jpeg_bytes
            self.latest_jpeg_sequence += 1
            self.frame_condition.notify_all()
        with self._state_lock:
            self.frame_count += 1
            self.frame_timestamps.append(sample_time)
            if len(self.frame_timestamps) >= 2:
                elapsed = self.frame_timestamps[-1] - self.frame_timestamps[0]
                if elapsed > 0:
                    self.preview_fps = (len(self.frame_timestamps) - 1) / elapsed
            self.latest_frame_size = len(jpeg_bytes)
            self.last_frame_time = frame_time
        self.maybe_insert_frame_snapshot_event()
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
            self.latest_metadata_json = metadata_json
            self.last_detection_summary = detection_summary

        for event in events[: self.max_events_per_metadata]:
            self.maybe_insert_detection_event(event, metadata_raw)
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
        if not self._active_mode_snapshot_enabled():
            return None
        class_name = event.get("class_name") or "unknown"
        if not self._snapshot_interval_ready(class_name):
            return None
        with self.frame_lock:
            jpeg_bytes = self.latest_jpeg
        if jpeg_bytes is None:
            return None
        safe_class = re.sub(r"[^A-Za-z0-9_-]+", "_", class_name).strip("_") or "unknown"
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
            self._mark_snapshot_written(class_name)
            return self._relative_project_path(path)
        except Exception as exc:
            with self._state_lock:
                self.last_event_error = f"Snapshot write failed: {exc}"
            return None

    def _build_snapshot_svg(self, jpeg_bytes, event):
        dimensions = self._parse_jpeg_dimensions(jpeg_bytes)
        image_width, image_height = dimensions or (1280, 720)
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
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{image_width}" height="{image_height}" viewBox="0 0 {image_width} {image_height}">\n'
            f'  <image href="data:image/jpeg;base64,{encoded}" width="{image_width}" height="{image_height}"/>\n'
            f'  <rect x="{x}" y="{y}" width="{width}" height="{height}" fill="none" stroke="#ff2f2f" stroke-width="4"/>\n'
            f'  <rect x="{x}" y="{label_top}" width="{label_width}" height="20" fill="#ff2f2f"/>\n'
            f'  <text x="{x + 6}" y="{label_y}" fill="#ffffff" font-family="Arial, sans-serif" font-size="14" font-weight="700">{label}</text>\n'
            '</svg>\n'
        )

    def _active_mode_snapshot_enabled(self):
        if not self.enable_snapshot:
            return False
        mode_id = self.active_profile.get("mode_id")
        mode_profile = self.config.get("modes", {}).get(mode_id, self.active_profile)
        return bool(mode_profile.get("enable_snapshot", True))

    def _snapshot_key(self, class_name):
        return (self.active_profile.get("mode_id") or "unknown", class_name or "unknown")

    def _snapshot_interval_ready(self, class_name):
        interval = max(0.0, float(self.snapshot_interval_seconds or 0.0))
        if interval <= 0:
            return True
        key = self._snapshot_key(class_name)
        with self._state_lock:
            last_time = self.last_snapshot_by_key.get(key)
        return last_time is None or time.time() - last_time >= interval

    def _mark_snapshot_written(self, class_name):
        key = self._snapshot_key(class_name)
        with self._state_lock:
            self.last_snapshot_by_key[key] = time.time()

    def _frame_snapshot_modes(self):
        return {"CLASSIFICATION", "POSE_DETECTION", "SEGMENTATION", "MONO_DEPTH", "PARALLEL"}

    def maybe_insert_frame_snapshot_event(self):
        mode_id = self.active_profile.get("mode_id")
        if mode_id not in self._frame_snapshot_modes():
            return False
        class_name = self.active_model_name or mode_id or "frame"
        if not self._active_mode_snapshot_enabled() or not self._snapshot_interval_ready(class_name):
            return False
        event = {
            "class_name": class_name,
            "confidence": None,
            "x": None,
            "y": None,
            "width": None,
            "height": None,
        }
        raw_metadata = self.latest_metadata_raw or ""
        return self.maybe_insert_detection_event(event, raw_metadata)

    def maybe_insert_detection_event(self, event, raw_metadata):
        if not self.enable_event_db:
            return False
        class_name = event.get("class_name") or "unknown"
        now = time.time()
        with self._state_lock:
            last_time = self.last_event_by_class.get(class_name)
            if last_time is not None and now - last_time < self.event_cooldown_seconds:
                return False
            self.last_event_by_class[class_name] = now
        snapshot_path = self.save_snapshot(event)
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
                mode_id=self.active_profile.get("mode_id"),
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
        detection_keys = {"label", "class", "class_name", "name", "confidence", "score", "probability", "bbox", "box", "rectangle", "x", "y", "width", "height"}
        return bool(detection_keys.intersection(value.keys()))

    def _normalize_detection_event(self, detection, frame_size):
        class_name = detection.get("class_name") or detection.get("label") or detection.get("class") or detection.get("name") or "unknown"
        confidence = self._to_float(detection.get("confidence") if detection.get("confidence") is not None else detection.get("score") if detection.get("score") is not None else detection.get("probability"))
        bbox = self._extract_bbox(detection)
        x = y = width = height = None
        if bbox:
            x, y, width, height = self._normalize_bbox_values(bbox, frame_size)
        return {"class_name": str(class_name), "confidence": confidence, "x": x, "y": y, "width": width, "height": height}

    def _extract_bbox(self, detection):
        for key in ("bbox", "box", "rectangle"):
            value = detection.get(key)
            if isinstance(value, dict):
                return (value.get("x"), value.get("y"), value.get("width") if value.get("width") is not None else value.get("w"), value.get("height") if value.get("height") is not None else value.get("h"))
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
                return (int(round(x * frame_width)), int(round(y * frame_height)), int(round(width * frame_width)), int(round(height * frame_height)))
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
            segment_length = int.from_bytes(jpeg_bytes[index:index + 2], "big")
            if segment_length < 2 or index + segment_length > len(jpeg_bytes):
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                height = int.from_bytes(jpeg_bytes[index + 3:index + 5], "big")
                width = int.from_bytes(jpeg_bytes[index + 5:index + 7], "big")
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
            return {str(key): self._make_json_safe(val, depth + 1) for key, val in list(value.items())[:40]}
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
            return f"metadata received, timestamp={timestamp}" if timestamp else "metadata received"
        labels = []
        for detection in detections[:5]:
            if not isinstance(detection, dict):
                continue
            label = detection.get("label") or detection.get("class") or detection.get("class_name") or detection.get("name")
            confidence = detection.get("confidence") or detection.get("score") or detection.get("probability")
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
        source_name = message.src.get_name() if message.src else None
        if message_type == Gst.MessageType.EOS:
            with self._state_lock:
                self.pipeline_state = "EOS"
                self._record_bus_message_locked("warning", "EOS", source_name, "End of stream")
            loop.quit()
        elif message_type == Gst.MessageType.ERROR:
            error, debug_info = message.parse_error()
            error_message = error.message
            if debug_info:
                error_message = f"{error.message}; debug: {debug_info}"
            with self._state_lock:
                self.last_error_message = error_message
                self.pipeline_state = "ERROR"
                self._record_bus_message_locked("error", "ERROR", source_name, error.message, debug_info)
            print("GStreamer ERROR:", source_name, error.message)
            if debug_info:
                print("GStreamer debug info:", debug_info)
            loop.quit()
        elif message_type == Gst.MessageType.STATE_CHANGED and message.src == self.pipeline:
            old_state, new_state, pending_state = message.parse_state_changed()
            state_text = (
                f"{Gst.Element.state_get_name(old_state)} -> "
                f"{Gst.Element.state_get_name(new_state)}"
            )
            pending_text = Gst.Element.state_get_name(pending_state)
            with self._state_lock:
                self.pipeline_state = Gst.Element.state_get_name(new_state)
                self._record_bus_message_locked(
                    "info",
                    "STATE_CHANGED",
                    source_name,
                    state_text,
                    f"pending={pending_text}",
                )
        return True

    def _record_bus_message_locked(self, level, message_type, source, message_text, debug_info=None):
        entry = {
            "time": datetime.now(timezone.utc).isoformat(),
            "level": level,
            "type": message_type,
            "source": source,
            "message": message_text,
            "debug": debug_info,
        }
        self.bus_messages.append(entry)
        self.bus_messages = self.bus_messages[-80:]
        self.last_bus_message = entry

    def _setup_wayland_environment(self):
        os.environ.setdefault("XDG_RUNTIME_DIR", "/dev/socket/weston")
        os.environ.setdefault("WAYLAND_DISPLAY", "wayland-1")
