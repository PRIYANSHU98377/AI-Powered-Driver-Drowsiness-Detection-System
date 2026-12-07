import os
import time
import threading
import urllib.request
import cv2
import numpy as np
import mediapipe as mp

# MediaPipe FaceMesh landmark indices for the six EAR points of each eye
LEFT_EYE = [362, 385, 387, 263, 373, 380]
RIGHT_EYE = [33, 160, 158, 133, 153, 144]

FACE_LANDMARKER_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "face_landmarker/face_landmarker/float16/1/face_landmarker.task"
)
FACE_LANDMARKER_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "face_landmarker.task"
)


def eye_aspect_ratio(p):
    """EAR = (|p2-p6| + |p3-p5|) / (2 * |p1-p4|)"""
    v1 = np.linalg.norm(p[1] - p[5])
    v2 = np.linalg.norm(p[2] - p[4])
    h = np.linalg.norm(p[0] - p[3])
    if h == 0:
        return 0.0
    return float((v1 + v2) / (2.0 * h))


def _placeholder_jpeg(message):
    """Render a dark placeholder frame when the webcam is unavailable."""
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    frame[:] = (30, 41, 59)
    cv2.rectangle(frame, (0, 0), (640, 36), (71, 85, 105), -1)
    cv2.putText(frame, "NO CAMERA SIGNAL", (14, 24),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    cv2.putText(frame, message, (60, 245),
                cv2.FONT_HERSHEY_SIMPLEX, 0.75, (203, 213, 225), 2)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return buf.tobytes() if ok else None


def _create_landmark_detector():
    """Return a callable (rgb_frame -> list_of_landmarks | None) and a close() fn."""
    if hasattr(mp, "solutions") and hasattr(mp.solutions, "face_mesh"):
        mesh = mp.solutions.face_mesh.FaceMesh(
            max_num_faces=1,
            refine_landmarks=True,
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5,
        )

        def detect(rgb_frame):
            res = mesh.process(rgb_frame)
            if res.multi_face_landmarks:
                return res.multi_face_landmarks[0].landmark
            return None

        return detect, mesh.close

    # Fallback for MediaPipe >= 0.10.30 where mp.solutions was removed
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python import vision

    if not os.path.exists(FACE_LANDMARKER_PATH):
        print("[Detector] Downloading face_landmarker.task model...")
        urllib.request.urlretrieve(FACE_LANDMARKER_URL, FACE_LANDMARKER_PATH)

    options = vision.FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=FACE_LANDMARKER_PATH),
        num_faces=1,
        min_face_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    landmarker = vision.FaceLandmarker.create_from_options(options)

    def detect(rgb_frame):
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        res = landmarker.detect(mp_img)
        if res.face_landmarks:
            return res.face_landmarks[0]
        return None

    return detect, landmarker.close


class Detector:
    def __init__(self, on_change, cam_index=0, ear_thresh=0.21,
                 warn_secs=1.0, sleep_secs=2.0):
        self.on_change = on_change
        self.cam_index = cam_index
        self.ear_thresh = float(ear_thresh)
        self.warn_secs = float(warn_secs)
        self.sleep_secs = float(sleep_secs)
        self.state = "NO_FACE"
        self.ear = None
        self.camera_ok = False
        self.running = False
        self._jpeg = _placeholder_jpeg("Starting camera...")
        self._lock = threading.Lock()
        self._settings_lock = threading.Lock()

    def get_settings(self):
        with self._settings_lock:
            return {
                "ear_threshold": self.ear_thresh,
                "warn_seconds": self.warn_secs,
                "sleep_seconds": self.sleep_secs,
            }

    def update_settings(self, ear_thresh=None, warn_secs=None, sleep_secs=None):
        with self._settings_lock:
            if ear_thresh is not None:
                self.ear_thresh = float(ear_thresh)
            if warn_secs is not None:
                self.warn_secs = float(warn_secs)
            if sleep_secs is not None:
                self.sleep_secs = float(sleep_secs)
            return {
                "ear_threshold": self.ear_thresh,
                "warn_seconds": self.warn_secs,
                "sleep_seconds": self.sleep_secs,
            }

    def start(self):
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self.running = False

    def get_jpeg(self):
        with self._lock:
            return self._jpeg

    def _open_camera(self):
        cap = cv2.VideoCapture(self.cam_index)
        if not cap.isOpened() and hasattr(cv2, "CAP_DSHOW"):
            cap.release()
            cap = cv2.VideoCapture(self.cam_index, cv2.CAP_DSHOW)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        return cap

    def _loop(self):
        cap = self._open_camera()
        detect_landmarks, close_detector = _create_landmark_detector()
        closed_since = None
        prev_state = None
        fail_count = 0

        try:
            while self.running:
                ok, frame = cap.read()
                if not ok:
                    self.camera_ok = False
                    fail_count += 1
                    if fail_count == 1 or fail_count % 30 == 0:
                        placeholder = _placeholder_jpeg(
                            f"Waiting for camera index {self.cam_index}..."
                        )
                        if placeholder:
                            with self._lock:
                                self._jpeg = placeholder
                    if fail_count >= 50:
                        cap.release()
                        time.sleep(0.5)
                        cap = self._open_camera()
                        fail_count = 0
                    else:
                        time.sleep(0.1)
                    continue

                fail_count = 0
                self.camera_ok = True
                h, w = frame.shape[:2]
                lm = detect_landmarks(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                state, avg = "NO_FACE", None

                with self._settings_lock:
                    ear_thresh = self.ear_thresh
                    warn_secs = self.warn_secs
                    sleep_secs = self.sleep_secs

                if lm is not None:
                    def pts(idx):
                        return np.array([[lm[i].x * w, lm[i].y * h] for i in idx])

                    left, right = pts(LEFT_EYE), pts(RIGHT_EYE)
                    avg = (eye_aspect_ratio(left) + eye_aspect_ratio(right)) / 2.0
                    if avg < ear_thresh:
                        if closed_since is None:
                            closed_since = time.time()
                        dur = time.time() - closed_since
                        if dur >= sleep_secs:
                            state = "SLEEPING"
                        elif dur >= warn_secs:
                            state = "DROWSY"
                        else:
                            state = "AWAKE"
                    else:
                        closed_since = None
                        state = "AWAKE"

                    colour = (0, 255, 0) if avg >= ear_thresh else (0, 0, 255)
                    for eye in (left, right):
                        cv2.polylines(frame, [eye.astype(np.int32)], True, colour, 1)
                else:
                    closed_since = None

                self.state, self.ear = state, avg
                if state != prev_state:
                    prev_state = state
                    try:
                        self.on_change(state, avg)
                    except Exception as e:
                        print("on_change error:", e)

                label = state + ("  EAR %.2f" % avg if avg is not None else "")
                bar = {
                    "AWAKE": (0, 160, 0),
                    "DROWSY": (0, 180, 255),
                    "SLEEPING": (0, 0, 255),
                    "NO_FACE": (120, 120, 120),
                }[state]
                cv2.rectangle(frame, (0, 0), (w, 32), bar, -1)
                cv2.putText(frame, label, (10, 22), cv2.FONT_HERSHEY_SIMPLEX,
                            0.7, (255, 255, 255), 2)
                ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok:
                    with self._lock:
                        self._jpeg = buf.tobytes()
        finally:
            cap.release()
            close_detector()
