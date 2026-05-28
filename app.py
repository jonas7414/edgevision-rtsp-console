#!/usr/bin/env python3

from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from pathlib import Path

from flask import Flask, Response, jsonify, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from config_manager import (
    get_active_mode_profile,
    load_config,
    save_config,
    set_active_mode,
    set_preview_fps,
    set_source,
    validate_mode_profile,
)
from db import clear_detection_events, get_class_summary_today, get_event_count, get_event_count_today, get_recent_events, init_db
from gst_worker import GstWorker
from rtsp_scanner import scan_rtsp_hosts


BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"

config = load_config(CONFIG_PATH)
model_switch_lock = threading.Lock()
db_path = BASE_DIR / config.get("db_path", "events.db")
snapshot_dir = BASE_DIR / config.get("snapshot_dir", "static/snapshots")
snapshot_dir.mkdir(parents=True, exist_ok=True)
if config.get("enable_event_db", True):
    init_db(db_path)
worker = GstWorker(config)
app = Flask(__name__)


def reload_runtime_config():
    global config, db_path, snapshot_dir
    config = load_config(CONFIG_PATH)
    db_path = BASE_DIR / config.get("db_path", "events.db")
    snapshot_dir = BASE_DIR / config.get("snapshot_dir", "static/snapshots")
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    if config.get("enable_event_db", True):
        init_db(db_path)
    worker.update_config(config)
    return config


def _video_files():
    upload_dir = BASE_DIR / config.get("upload_dir", "static/uploads/videos")
    upload_dir.mkdir(parents=True, exist_ok=True)
    return [
        path.relative_to(BASE_DIR).as_posix()
        for path in sorted(upload_dir.glob("*"))
        if path.is_file() and path.suffix.lower() in {".mp4", ".mov", ".m4v", ".h264"}
    ]


def _payload_last(payload, key):
    if hasattr(payload, "getlist"):
        values = payload.getlist(key)
        return values[-1] if values else None
    return payload.get(key)


def _payload_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")



def _read_text(path, default=None):
    try:
        return Path(path).read_text(errors="replace").strip()
    except (OSError, ValueError):
        return default


def _read_number(path, default=None):
    value = _read_text(path)
    if value in (None, ""):
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _milli_c_to_c(value):
    if value is None:
        return None
    return round(float(value) / 1000.0, 1)


def _read_meminfo():
    values = {}
    text = _read_text("/proc/meminfo", "") or ""
    for line in text.splitlines():
        parts = line.replace(":", "").split()
        if len(parts) >= 2:
            try:
                values[parts[0]] = int(parts[1])
            except ValueError:
                pass
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    used = total - available if total is not None and available is not None else None
    return {
        "total_kb": total,
        "available_kb": available,
        "used_kb": used,
        "used_percent": round((used / total) * 100, 1) if total and used is not None else None,
    }


def _collect_thermal():
    zones = []
    for zone in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
        name = _read_text(zone / "type")
        temp_c = _milli_c_to_c(_read_number(zone / "temp"))
        if name and temp_c is not None:
            zones.append({"zone": zone.name, "name": name, "temp_c": temp_c})
    groups = {
        "soc": [z for z in zones if "soc" in z["name"]],
        "cpu": [z for z in zones if z["name"].startswith("cpu") or "cpuss" in z["name"]],
        "gpu": [z for z in zones if "gpu" in z["name"]],
        "camera": [z for z in zones if "camss" in z["name"]],
        "video": [z for z in zones if "video" in z["name"]],
        "memory": [z for z in zones if "ddr" in z["name"] or "sdram" in z["name"]],
        "nsp": [z for z in zones if "nsp" in z["name"]],
    }
    summary = {}
    for key, items in groups.items():
        if items:
            hottest = max(items, key=lambda item: item["temp_c"])
            summary[key] = {"temp_c": hottest["temp_c"], "name": hottest["name"]}
    hottest = max(zones, key=lambda item: item["temp_c"], default=None)
    return {"zones": zones, "summary": summary, "hottest": hottest}


def _collect_cpu_freq():
    cores = []
    for cpu in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*")):
        cpufreq = cpu / "cpufreq"
        if not cpufreq.is_dir():
            continue
        cores.append({
            "cpu": cpu.name,
            "cur_khz": _read_number(cpufreq / "scaling_cur_freq"),
            "min_khz": _read_number(cpufreq / "scaling_min_freq"),
            "max_khz": _read_number(cpufreq / "scaling_max_freq"),
            "governor": _read_text(cpufreq / "scaling_governor"),
        })
    policies = []
    for policy in sorted(Path("/sys/devices/system/cpu/cpufreq").glob("policy*")):
        policies.append({
            "policy": policy.name,
            "related_cpus": _read_text(policy / "related_cpus"),
            "available_frequencies": _read_text(policy / "scaling_available_frequencies"),
            "available_governors": _read_text(policy / "scaling_available_governors"),
        })
    return {"cores": cores, "policies": policies}


def _collect_devfreq():
    devices = []
    for device in sorted(Path("/sys/class/devfreq").glob("*")):
        if not device.exists():
            continue
        devices.append({
            "name": device.name,
            "governor": _read_text(device / "governor"),
            "cur_hz": _read_number(device / "cur_freq"),
            "target_hz": _read_number(device / "target_freq"),
            "min_hz": _read_number(device / "min_freq"),
            "max_hz": _read_number(device / "max_freq"),
            "available_frequencies": _read_text(device / "available_frequencies"),
        })
    htp_candidates = [
        item for item in devices
        if any(token in item["name"].lower() for token in ("htp", "npu", "hexagon", "cdsp", "adsp", "dsp", "q6", "hmx", "hvx", "turing", "nsp"))
    ]
    return {"devices": devices, "htp_candidates": htp_candidates}


def _collect_hwmon():
    fans = []
    for hwmon in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        name = _read_text(hwmon / "name")
        fan_rpm = _read_number(hwmon / "fan1_input")
        temp1 = _milli_c_to_c(_read_number(hwmon / "temp1_input"))
        temp2 = _milli_c_to_c(_read_number(hwmon / "temp2_input"))
        if name or fan_rpm is not None or temp1 is not None or temp2 is not None:
            fans.append({
                "name": name or hwmon.name,
                "fan_rpm": fan_rpm,
                "pwm": _read_number(hwmon / "pwm1"),
                "pwm_enable": _read_number(hwmon / "pwm1_enable"),
                "fan_fault": _read_number(hwmon / "fan1_fault"),
                "temp1_c": temp1,
                "temp2_c": temp2,
            })
    return fans


def _collect_storage():
    usage = shutil.disk_usage(BASE_DIR)
    return {
        "path": str(BASE_DIR),
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "used_percent": round((usage.used / usage.total) * 100, 1) if usage.total else None,
    }


def _collect_network():
    interfaces = []
    for iface in sorted(Path("/sys/class/net").glob("*")):
        if iface.name == "lo":
            continue
        stats = iface / "statistics"
        interfaces.append({
            "name": iface.name,
            "operstate": _read_text(iface / "operstate"),
            "rx_bytes": _read_number(stats / "rx_bytes"),
            "tx_bytes": _read_number(stats / "tx_bytes"),
            "rx_errors": _read_number(stats / "rx_errors"),
            "tx_errors": _read_number(stats / "tx_errors"),
        })
    return interfaces


def _collect_remoteproc():
    items = []
    for remote in sorted(Path("/sys/class/remoteproc").glob("remoteproc*")):
        items.append({
            "name": _read_text(remote / "name") or remote.name,
            "state": _read_text(remote / "state"),
            "firmware": _read_text(remote / "firmware"),
        })
    return items


def _collect_fastrpc():
    return [path.name for path in sorted(Path("/dev").glob("fastrpc-*"))] + [path.name for path in sorted(Path("/dev").glob("adsprpc-*"))]


def _collect_clock_debug():
    clk_summary = Path("/sys/kernel/debug/clk/clk_summary")
    readable = os.access(clk_summary, os.R_OK)
    candidates = []
    if readable:
        text = _read_text(clk_summary, "") or ""
        tokens = ("htp", "npu", "hexagon", "cdsp", "adsp", "dsp", "q6", "hmx", "hvx", "turing", "nsp")
        candidates = [line.strip() for line in text.splitlines() if any(token in line.lower() for token in tokens)][:80]
    return {"clk_summary_readable": readable, "candidate_lines": candidates}


def collect_system_telemetry():
    uptime_text = _read_text("/proc/uptime", "") or ""
    uptime_seconds = None
    if uptime_text:
        try:
            uptime_seconds = float(uptime_text.split()[0])
        except (ValueError, IndexError):
            pass
    return {
        "platform": {
            "model": (_read_text("/proc/device-tree/model") or "").replace("\x00", ""),
            "kernel": os.uname().release,
            "machine": os.uname().machine,
        },
        "uptime_seconds": uptime_seconds,
        "loadavg": _read_text("/proc/loadavg"),
        "memory": _read_meminfo(),
        "thermal": _collect_thermal(),
        "cpu_freq": _collect_cpu_freq(),
        "devfreq": _collect_devfreq(),
        "hwmon": _collect_hwmon(),
        "storage": _collect_storage(),
        "network": _collect_network(),
        "remoteproc": _collect_remoteproc(),
        "fastrpc_devices": _collect_fastrpc(),
        "clock_debug": _collect_clock_debug(),
    }

def _restart_process():
    try:
        worker.stop()
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(sys.executable, [sys.executable] + sys.argv)


def _schedule_restart(delay=0.5):
    timer = threading.Timer(delay, _restart_process)
    timer.daemon = True
    timer.start()


@app.route("/")
def index():
    recent_events = get_recent_events(10, db_path=db_path)
    event_count_today = get_event_count_today(db_path=db_path)
    class_summary_today = get_class_summary_today(db_path=db_path)
    active_profile = get_active_mode_profile(config)
    return render_template(
        "dashboard.html",
        running=worker.is_running(),
        last_error=worker.get_last_error(),
        recent_events=recent_events,
        event_count_today=event_count_today,
        class_summary_today=class_summary_today,
        active_mode=config.get("active_mode"),
        active_profile=active_profile,
        modes=config.get("modes", {}),
        source=config.get("source", {}),
        preview_fps=config.get("preview_fps", {}),
        video_files=_video_files(),
        model_switch_error=worker.get_status().get("model_switch_error"),
    )


@app.route("/video_feed")
def video_feed():
    def generate():
        last_sequence = 0
        while True:
            frame, last_sequence = worker.wait_for_next_jpeg(last_sequence)
            if frame is None:
                time.sleep(0.05)
                continue
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: " + str(len(frame)).encode("ascii") + b"\r\n\r\n"
                + frame
                + b"\r\n"
            )

    return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/latest_frame.jpg")
def latest_frame():
    frame = worker.get_latest_jpeg()
    if not frame:
        return Response(status=204)
    response = Response(frame, mimetype="image/jpeg")
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@app.route("/start", methods=["GET", "POST"])
def start():
    reload_runtime_config()
    worker.start()
    if request.is_json:
        return jsonify(worker.get_status())
    return redirect(url_for("index"))


@app.route("/stop", methods=["GET", "POST"])
def stop():
    worker.stop()
    if request.is_json:
        return jsonify(worker.get_status())
    return redirect(url_for("index"))


@app.route("/admin/restart", methods=["POST"])
def restart_flask():
    _schedule_restart()
    return jsonify({"ok": True, "restarting": True})


@app.route("/api/modes")
def api_modes():
    return jsonify({"active_mode": config.get("active_mode"), "modes": config.get("modes", {})})


@app.route("/models")
def models_page():
    return redirect(url_for("index"))


@app.route("/api/models")
def api_models():
    return api_modes()


@app.route("/modes/switch", methods=["POST"])
@app.route("/models/switch", methods=["POST"])
def switch_mode():
    requested_mode_id = request.form.get("mode_id") or request.form.get("model_id")
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        requested_mode_id = payload.get("mode_id") or payload.get("model_id") or requested_mode_id

    with model_switch_lock:
        try:
            current_config = load_config(CONFIG_PATH)
            modes = current_config.get("modes", {})
            if requested_mode_id not in modes:
                raise ValueError(f"Unknown mode_id: {requested_mode_id}")
            ok, error = validate_mode_profile(modes[requested_mode_id], mode_id=requested_mode_id, check_files=True)
            if not ok:
                raise ValueError(error)
            was_running = worker.is_running()
            if was_running:
                worker.stop()
            updated_config = set_active_mode(current_config, requested_mode_id)
            save_config(updated_config, CONFIG_PATH)
            reload_runtime_config()
            if was_running:
                worker.start()
            worker.set_model_switch_error(None)
        except Exception as exc:
            worker.set_model_switch_error(str(exc))
            if request.is_json:
                return jsonify({"ok": False, "error": str(exc)}), 400
            return redirect(url_for("index"))

    if request.is_json:
        return jsonify({"ok": True, "active_mode": requested_mode_id})
    return redirect(url_for("index"))


@app.route("/source", methods=["POST"])
def update_source():
    payload = request.get_json(silent=True) if request.is_json else request.form
    source_type = payload.get("source_type") or payload.get("type")
    rtsp_url = payload.get("rtsp_url")
    video_path = payload.get("video_path")
    video_once = _payload_last(payload, "video_once")
    video_loop_value = _payload_last(payload, "video_loop")
    if video_once is not None:
        video_loop = not _payload_bool(video_once)
    elif video_loop_value is not None:
        video_loop = _payload_bool(video_loop_value, default=True)
    else:
        video_loop = None
    try:
        was_running = worker.is_running()
        if was_running:
            worker.stop()
        updated_config = set_source(
            load_config(CONFIG_PATH),
            source_type=source_type,
            rtsp_url=rtsp_url,
            video_path=video_path,
            video_loop=video_loop,
            camera_id=payload.get("camera_id"),
            camera_width=payload.get("camera_width"),
            camera_height=payload.get("camera_height"),
            camera_framerate=payload.get("camera_framerate"),
            rtsp_latency=payload.get("rtsp_latency"),
        )
        save_config(updated_config, CONFIG_PATH)
        reload_runtime_config()
        if was_running:
            worker.start()
    except Exception as exc:
        if request.is_json:
            return jsonify({"ok": False, "error": str(exc)}), 400
    if request.is_json:
        return jsonify({"ok": True, "source": config.get("source")})
    return redirect(url_for("index"))


@app.route("/settings/preview", methods=["POST"])
def update_preview_settings():
    payload = request.get_json(silent=True) if request.is_json else request.form
    try:
        updated_config = set_preview_fps(
            load_config(CONFIG_PATH),
            video=payload.get("preview_fps_video"),
            rtsp=payload.get("preview_fps_rtsp"),
            heavy=payload.get("preview_fps_heavy"),
        )
        save_config(updated_config, CONFIG_PATH)
        reload_runtime_config()
    except Exception as exc:
        if request.is_json:
            return jsonify({"ok": False, "error": str(exc)}), 400
    if request.is_json:
        return jsonify({"ok": True, "preview_fps": config.get("preview_fps", {})})
    return redirect(url_for("index"))


@app.route("/api/source/config")
def api_source_config():
    return jsonify({"source": config.get("source", {}), "video_files": _video_files()})


@app.route("/upload", methods=["POST"])
def upload_video():
    file = request.files.get("video")
    if not file or not file.filename:
        return redirect(url_for("index"))
    filename = secure_filename(file.filename)
    if not filename:
        return redirect(url_for("index"))
    upload_dir = BASE_DIR / config.get("upload_dir", "static/uploads/videos")
    upload_dir.mkdir(parents=True, exist_ok=True)
    target = upload_dir / filename
    file.save(target)
    relative = target.relative_to(BASE_DIR).as_posix()
    updated_config = set_source(load_config(CONFIG_PATH), "video", video_path=relative, video_loop=True)
    save_config(updated_config, CONFIG_PATH)
    reload_runtime_config()
    return redirect(url_for("index"))


@app.route("/api/rtsp/scan", methods=["GET", "POST"])
def api_rtsp_scan():
    payload = request.get_json(silent=True) if request.is_json else request.values
    subnet = payload.get("subnet") or config.get("rtsp_scan_subnet") or None
    timeout = payload.get("timeout") or 8
    try:
        result = scan_rtsp_hosts(subnet=subnet, timeout=int(timeout))
        return jsonify({"ok": True, **result})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/events")
def api_events():
    try:
        limit = int(request.args.get("limit", 10))
    except ValueError:
        limit = 10
    limit = max(1, min(limit, 200))
    return jsonify(
        {
            "events": get_recent_events(limit, db_path=db_path),
            "event_count_today": get_event_count_today(db_path=db_path),
            "event_count": get_event_count(db_path=db_path),
            "class_summary_today": get_class_summary_today(db_path=db_path),
        }
    )


@app.route("/api/events/clear", methods=["POST", "DELETE"])
def api_events_clear():
    deleted = clear_detection_events(db_path=db_path)
    return jsonify({
        "ok": True,
        "deleted": deleted,
        "events": [],
        "event_count_today": 0,
        "event_count": 0,
        "class_summary_today": [],
    })


@app.route("/api/system/telemetry")
def api_system_telemetry():
    return jsonify(collect_system_telemetry())


@app.route("/status")
def status():
    return jsonify(worker.get_status())


if __name__ == "__main__":
    app.run(
        host=config.get("flask_host", "0.0.0.0"),
        port=int(config.get("flask_port", 5000)),
        debug=True,
        use_reloader=False,
        threaded=True,
    )
