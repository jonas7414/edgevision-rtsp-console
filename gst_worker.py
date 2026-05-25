#!/usr/bin/env python3

import os
import threading
from datetime import datetime, timezone

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gst, GLib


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
        self.config = config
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
        self.last_error_message = None
        self.pipeline_state = "STOPPED"

        _ensure_gst_initialized()
        self._setup_wayland_environment()

    def start(self):
        with self._state_lock:
            if self._running:
                return

            self.thread = threading.Thread(
                target=self._run_pipeline,
                name="gst-worker",
                daemon=True,
            )
            self._running = True
            self.thread.start()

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
            "overlay": _create_element("qtivoverlay", "overlay"),
            "display_tee": _create_element("tee", "display_tee"),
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

        if not enable_wayland and not enable_flask:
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
        ]

        if enable_wayland:
            link_orders.append(["display_tee", "queue_display", "display"])
        if enable_flask:
            link_orders.append(
                ["display_tee", "queue_flask", "videoconvert", "jpegenc", "appsink"]
            )
        if not enable_wayland and not enable_flask:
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
        Gst.util_set_object_arg(elements["mltflite"], "model", self.config["model_path"])

        threshold = float(self.config.get("confidence_threshold", 75.0))
        settings = f'{{"confidence": {threshold:.1f}}}'
        Gst.util_set_object_arg(elements["mlvdetection"], "settings", settings)
        Gst.util_set_object_arg(elements["mlvdetection"], "results", "4")
        Gst.util_set_object_arg(
            elements["mlvdetection"],
            "module",
            self.config.get("detection_module", "yolov8"),
        )
        Gst.util_set_object_arg(
            elements["mlvdetection"], "labels", self.config["label_path"]
        )

        Gst.util_set_object_arg(elements["capsfilter_1"], "caps", "text/x-raw")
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

        if "fakesink" in elements:
            Gst.util_set_object_arg(elements["fakesink"], "sync", "false")

        for queue_name in ("queue_display", "queue_flask", "queue_fakesink"):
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
