#!/usr/bin/env python3

import json
import time
from pathlib import Path

from flask import Flask, Response, jsonify, redirect, render_template, url_for

from gst_worker import GstWorker


BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"


def load_config():
    with CONFIG_PATH.open("r", encoding="utf-8") as config_file:
        return json.load(config_file)


config = load_config()
worker = GstWorker(config)
app = Flask(__name__)


@app.route("/")
def index():
    return render_template(
        "dashboard.html",
        running=worker.is_running(),
        last_error=worker.get_last_error(),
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
    worker.start()
    return redirect(url_for("index"))


@app.route("/stop", methods=["GET", "POST"])
def stop():
    worker.stop()
    return redirect(url_for("index"))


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
