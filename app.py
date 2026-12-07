import math
import logging
import os
import time
import threading
import collections
from datetime import datetime
from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request

load_dotenv()

import store
from detector import Detector
from hardware import Arduino
from notifier import Notifier

app = Flask(__name__)
arduino = Arduino((os.getenv("ARDUINO_PORT") or "").strip() or None)
notifier = Notifier(int(os.getenv("ALERT_COOLDOWN", "60")))
ear_hist = collections.deque(maxlen=120)          # last ~60 s of EAR values
ear_lock = threading.Lock()
location_lock = threading.Lock()
latest_location = None
CODES = {"AWAKE": "A", "DROWSY": "W", "SLEEPING": "S", "NO_FACE": "N"}
started = time.time()


def current_location():
    now = time.time()
    with location_lock:
        location = latest_location.copy() if latest_location else None

    if location and 0 <= now - location["timestamp"] < 600:
        return location

    try:
        lat = float(os.getenv("DEFAULT_LAT", ""))
        lon = float(os.getenv("DEFAULT_LON", ""))
    except (TypeError, ValueError):
        return None

    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return {"lat": lat, "lon": lon, "acc": None}


def on_change(state, ear):
    store.log(state, ear)
    if state == "SLEEPING":
        photo = det.get_jpeg()
        if photo:
            snapshot_dir = os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "snapshots"
            )
            filename = datetime.now().strftime("sleeping_%Y%m%d_%H%M%S_%f.jpg")
            try:
                os.makedirs(snapshot_dir, exist_ok=True)
                with open(os.path.join(snapshot_dir, filename), "wb") as snapshot:
                    snapshot.write(photo)
            except OSError:
                logging.exception("Could not save the driver safety snapshot.")

        notifier.send(
            "\U0001F6A8 DRIVER SAFETY ALERT \U0001F6A8\n\n"
            "Warning: Driver Sleeping!\n\n"
            "Please check the driver immediately.\n\n"
            "System: Driver Safety Alert",
            photo=photo,
            location=current_location(),
        )


det = Detector(on_change,
               cam_index=int(os.getenv("CAMERA_INDEX", "0")),
               ear_thresh=float(os.getenv("EAR_THRESHOLD", "0.21")),
               warn_secs=float(os.getenv("WARN_SECONDS", "1.0")),
               sleep_secs=float(os.getenv("SLEEP_SECONDS", "2.0")))


def heartbeat():
    """Every 0.5 s: refresh the Arduino (fail-safe) and record EAR history."""
    while True:
        arduino.send(CODES.get(det.state, "N"))
        ear_val = round(det.ear, 3) if det.ear is not None else None
        with ear_lock:
            ear_hist.append({
                "t": datetime.now().strftime("%H:%M:%S"),
                "ear": ear_val,
            })
        time.sleep(0.5)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/video_feed")
def video_feed():
    def gen():
        while True:
            jpg = det.get_jpeg()
            if jpg:
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n")
            time.sleep(0.04)
    return Response(gen(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/api/location", methods=["POST"])
def receive_location():
    global latest_location

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Expected JSON with lat, lon, and acc values."), 400
    if any(isinstance(data.get(key), bool) for key in ("lat", "lon", "acc")):
        return jsonify(error="Latitude, longitude, and accuracy must be numbers."), 400

    try:
        lat = float(data["lat"])
        lon = float(data["lon"])
        acc = float(data["acc"])
    except (KeyError, TypeError, ValueError):
        return jsonify(error="Latitude, longitude, and accuracy must be numbers."), 400

    if not all(math.isfinite(value) for value in (lat, lon, acc)):
        return jsonify(error="Location values must be finite numbers."), 400
    if not (-90 <= lat <= 90):
        return jsonify(error="Latitude must be between -90 and 90."), 400
    if not (-180 <= lon <= 180):
        return jsonify(error="Longitude must be between -180 and 180."), 400
    if acc < 0:
        return jsonify(error="Accuracy must not be negative."), 400

    timestamp = time.time()
    with location_lock:
        latest_location = {
            "lat": lat,
            "lon": lon,
            "acc": acc,
            "timestamp": timestamp,
        }
    return jsonify(
        lat=lat,
        lon=lon,
        acc=acc,
        timestamp=datetime.fromtimestamp(timestamp).isoformat(timespec="seconds"),
    )


@app.route("/api/status")
def status():
    settings = det.get_settings()
    with ear_lock:
        history = list(ear_hist)
    return jsonify(
        state=det.state,
        ear=round(det.ear, 3) if det.ear is not None else None,
        threshold=settings["ear_threshold"],
        warn_seconds=settings["warn_seconds"],
        sleep_seconds=settings["sleep_seconds"],
        today=store.today_count(),
        uptime=int(time.time() - started),
        arduino=arduino.connected,
        camera_ok=det.camera_ok,
        ear_hist=history,
    )


@app.route("/api/stats")
def stats():
    bucket = request.args.get("bucket", 15, type=int)
    hours = request.args.get("hours", 6, type=int)
    return jsonify(store.per_bucket(bucket, hours))


@app.route("/api/events")
def events():
    if request.args.get("format") == "csv":
        return Response(
            store.export_csv(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=drowsiness_events.csv"},
        )
    limit = request.args.get("limit", 15, type=int)
    limit = max(1, min(5000, limit))
    return jsonify(store.recent(limit))


@app.route("/api/settings", methods=["GET", "POST"])
def settings():
    if request.method == "GET":
        return jsonify(det.get_settings())

    data = request.get_json(silent=True)
    if data is None:
        data = request.form.to_dict()

    current = det.get_settings()
    try:
        ear_thresh = float(data.get("ear_threshold", current["ear_threshold"]))
        warn_secs = float(data.get("warn_seconds", current["warn_seconds"]))
        sleep_secs = float(data.get("sleep_seconds", current["sleep_seconds"]))
    except (TypeError, ValueError):
        return jsonify(error="All settings must be valid numbers."), 400

    if not all(math.isfinite(v) for v in (ear_thresh, warn_secs, sleep_secs)):
        return jsonify(error="Settings values must be finite numbers."), 400
    if not (0.05 <= ear_thresh <= 0.50):
        return jsonify(error="EAR threshold must be between 0.05 and 0.50."), 400
    if not (0.2 <= warn_secs <= 30.0):
        return jsonify(error="Warning seconds must be between 0.2 and 30.0."), 400
    if not (0.5 <= sleep_secs <= 60.0):
        return jsonify(error="Sleep seconds must be between 0.5 and 60.0."), 400
    if sleep_secs < warn_secs:
        return jsonify(error="Sleep seconds must be greater than or equal to warning seconds."), 400

    updated = det.update_settings(
        ear_thresh=round(ear_thresh, 3),
        warn_secs=round(warn_secs, 2),
        sleep_secs=round(sleep_secs, 2),
    )
    return jsonify(updated)


if __name__ == "__main__":
    det.start()
    threading.Thread(target=heartbeat, daemon=True).start()
    print("Dashboard: http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=False)
