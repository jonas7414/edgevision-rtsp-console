#!/usr/bin/env python3

import threading
import time
from pathlib import Path

from flask import Flask, Response, jsonify, redirect, render_template, request, url_for

from config_manager import (
    get_active_model_profile,
    load_config,
    save_config,
    set_active_model,
    validate_model_profile,
)
from db import get_class_summary_today, get_event_count_today, get_recent_events, init_db
from gst_worker import GstWorker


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


@app.route("/")
def index():
    recent_events = get_recent_events(50, db_path=db_path)
    event_count_today = get_event_count_today(db_path=db_path)
    class_summary_today = get_class_summary_today(db_path=db_path)
    active_profile = get_active_model_profile(config)
    return render_template(
        "dashboard.html",
        running=worker.is_running(),
        last_error=worker.get_last_error(),
        recent_events=recent_events,
        event_count_today=event_count_today,
        class_summary_today=class_summary_today,
        active_model=config.get("active_model"),
        active_profile=active_profile,
        models=config.get("models", {}),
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

    return Response(
        generate(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )


@app.route("/start", methods=["GET", "POST"])
def start():
    reload_runtime_config()
    worker.start()
    return redirect(url_for("index"))


@app.route("/stop", methods=["GET", "POST"])
def stop():
    worker.stop()
    return redirect(url_for("index"))


@app.route("/models")
def models_page():
    return redirect(url_for("index"))


@app.route("/api/models")
def api_models():
    return jsonify(
        {
            "active_model": config.get("active_model"),
            "models": config.get("models", {}),
        }
    )


@app.route("/models/switch", methods=["POST"])
def switch_model():
    requested_model_id = request.form.get("model_id")
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        requested_model_id = payload.get("model_id", requested_model_id)

    with model_switch_lock:
        try:
            current_config = load_config(CONFIG_PATH)
            models = current_config.get("models", {})
            if requested_model_id not in models:
                raise ValueError(f"Unknown model_id: {requested_model_id}")

            ok, error = validate_model_profile(
                models[requested_model_id],
                model_id=requested_model_id,
                check_files=True,
            )
            if not ok:
                raise ValueError(error)

            was_running = worker.is_running()
            if was_running:
                worker.stop()

            updated_config = set_active_model(current_config, requested_model_id)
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
        return jsonify({"ok": True, "active_model": requested_model_id})
    return redirect(url_for("index"))


@app.route("/api/events")
def api_events():
    try:
        limit = int(request.args.get("limit", 50))
    except ValueError:
        limit = 50
    limit = max(1, min(limit, 200))
    return jsonify(
        {
            "events": get_recent_events(limit, db_path=db_path),
            "event_count_today": get_event_count_today(db_path=db_path),
            "class_summary_today": get_class_summary_today(db_path=db_path),
        }
    )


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
