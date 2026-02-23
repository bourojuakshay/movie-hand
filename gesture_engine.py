"""
Smart Hand Gesture Virtual Mouse & Media Control Engine
-------------------------------------------------------
Uses MediaPipe HandLandmarker (Tasks API v0.10+) + OpenCV.

Gesture → Action mapping:
  ☝️  Index only up        → Move mouse (index fingertip position)
  🤏  Pinch (index+thumb)  → Left click
  ✌️  Peace (index+middle) → Right click
  👍  Thumbs up            → Volume Up
  👎  Thumbs down          → Volume Down
  ✋  Open hand             → Idle / stop moving
  ✊  Fist                  → Idle

Launched by GestureService.java via ProcessBuilder. Runs until SIGTERM.
"""

import sys
import time
import signal
import os
import math
import threading

# ── Graceful shutdown ────────────────────────────────────────────────────────
def handle_sigterm(sig, frame):
    print("[gesture] SIGTERM received — shutting down.", flush=True)
    sys.exit(0)

signal.signal(signal.SIGTERM, handle_sigterm)
print("[gesture] Starting up…", flush=True)

# ── Dependency imports ───────────────────────────────────────────────────────
try:
    import cv2
except ImportError:
    print("[gesture] ERROR: opencv-python not installed.", flush=True)
    sys.exit(1)

try:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
except ImportError as e:
    print(f"[gesture] ERROR: mediapipe import failed — {e}", flush=True)
    sys.exit(1)

try:
    import pyautogui
    pyautogui.FAILSAFE = False   # disable corner-kill so mouse can reach edges
    pyautogui.PAUSE = 0.01
except ImportError:
    print("[gesture] ERROR: pyautogui not installed.", flush=True)
    sys.exit(1)

# ── Model path ───────────────────────────────────────────────────────────────
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(SCRIPT_DIR, "hand_landmarker.task")

if not os.path.exists(MODEL_PATH):
    print(f"[gesture] ERROR: Model not found at {MODEL_PATH}", flush=True)
    print("[gesture] Download: curl -L https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task -o hand_landmarker.task", flush=True)
    sys.exit(1)

# ── Screen dimensions ────────────────────────────────────────────────────────
SCREEN_W, SCREEN_H = pyautogui.size()
print(f"[gesture] Screen: {SCREEN_W}x{SCREEN_H}", flush=True)

# ── Landmark indices (MediaPipe 21-point hand model) ─────────────────────────
WRIST        = 0
THUMB_TIP    = 4;  THUMB_IP  = 3;  THUMB_MCP = 2
INDEX_TIP    = 8;  INDEX_PIP = 6;  INDEX_MCP = 5
MIDDLE_TIP   = 12; MIDDLE_PIP = 10
RING_TIP     = 16; RING_PIP   = 14
PINKY_TIP    = 20; PINKY_PIP  = 18

# ── Helpers ──────────────────────────────────────────────────────────────────
def dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)

def finger_up(tip, pip):
    """True if fingertip is above its pip (finger extended)."""
    return tip.y < pip.y

def thumb_up(lm):
    """True if thumb is raised clearly above its MCP."""
    return lm[THUMB_TIP].y < lm[THUMB_MCP].y - 0.04

def thumb_down(lm):
    """True if thumb tip is clearly below wrist."""
    return lm[THUMB_TIP].y > lm[WRIST].y + 0.05

def pinch_distance(lm):
    return dist(lm[INDEX_TIP], lm[THUMB_TIP])

def classify_gesture(lm):
    """Returns a (gesture_name, display_label) tuple."""
    idx_up    = finger_up(lm[INDEX_TIP],  lm[INDEX_PIP])
    mid_up    = finger_up(lm[MIDDLE_TIP], lm[MIDDLE_PIP])
    ring_up   = finger_up(lm[RING_TIP],   lm[RING_PIP])
    pinky_up  = finger_up(lm[PINKY_TIP],  lm[PINKY_PIP])
    t_up      = thumb_up(lm)
    t_down    = thumb_down(lm)

    pinch = pinch_distance(lm) < 0.06

    all_up  = idx_up and mid_up and ring_up and pinky_up
    none_up = not idx_up and not mid_up and not ring_up and not pinky_up

    if pinch and not mid_up:
        return "left_click",   "🤏 Left Click"
    if idx_up and mid_up and not ring_up and not pinky_up:
        return "right_click",  "✌️  Right Click"
    if idx_up and not mid_up and not ring_up and not pinky_up:
        return "mouse_move",   "☝️  Mouse Move"
    if t_up and none_up:
        return "vol_up",       "👍 Volume Up"
    if t_down and none_up:
        return "vol_down",     "👎 Volume Down"
    if all_up:
        return "idle",         "✋ Idle"
    if none_up:
        return "idle",         "✊ Idle"
    return "idle",             "🤚 Idle"

# ── Volume control (macOS via osascript) ─────────────────────────────────────
_vol_lock = threading.Lock()
_last_vol_time = 0
VOL_COOLDOWN = 0.5   # seconds between volume actions

def adjust_volume(direction: str):
    global _last_vol_time
    now = time.time()
    with _vol_lock:
        if now - _last_vol_time < VOL_COOLDOWN:
            return
        _last_vol_time = now

    if direction == "up":
        os.system("osascript -e 'set volume output volume (output volume of (get volume settings) + 10)'")
        print("[gesture] Volume Up ↑", flush=True)
    else:
        os.system("osascript -e 'set volume output volume (output volume of (get volume settings) - 10)'")
        print("[gesture] Volume Down ↓", flush=True)

# ── Click cooldown ───────────────────────────────────────────────────────────
_last_click_time = 0
CLICK_COOLDOWN = 0.7   # seconds between clicks

def do_click(button="left"):
    global _last_click_time
    now = time.time()
    if now - _last_click_time < CLICK_COOLDOWN:
        return
    _last_click_time = now
    pyautogui.click(button=button)
    print(f"[gesture] {button.capitalize()} click fired.", flush=True)

# ── Smooth mouse movement (exponential moving average) ───────────────────────
_smooth_x = None
_smooth_y = None
SMOOTH_ALPHA = 0.4   # 0=very smooth (laggy), 1=raw (jittery)

def smooth_move(raw_x, raw_y):
    global _smooth_x, _smooth_y
    if _smooth_x is None:
        _smooth_x, _smooth_y = raw_x, raw_y
    else:
        _smooth_x = SMOOTH_ALPHA * raw_x + (1 - SMOOTH_ALPHA) * _smooth_x
        _smooth_y = SMOOTH_ALPHA * raw_y + (1 - SMOOTH_ALPHA) * _smooth_y
    pyautogui.moveTo(int(_smooth_x), int(_smooth_y))

# Camera-to-screen mapping margins (ignore frame edges to reduce jitter)
MARGIN_X = 0.15   # ignore outer 15% on left/right
MARGIN_Y = 0.15

def cam_to_screen(lm_x, lm_y):
    """Map a normalized landmark position to screen coordinates."""
    # Clamp to active zone
    lm_x = max(MARGIN_X, min(1 - MARGIN_X, lm_x))
    lm_y = max(MARGIN_Y, min(1 - MARGIN_Y, lm_y))
    # Normalize within active zone
    nx = (lm_x - MARGIN_X) / (1 - 2 * MARGIN_X)
    ny = (lm_y - MARGIN_Y) / (1 - 2 * MARGIN_Y)
    return nx * SCREEN_W, ny * SCREEN_H

# ── OpenCV drawing helpers ───────────────────────────────────────────────────
COLORS = {
    "mouse_move":  (0, 232, 122),
    "left_click":  (77, 140, 255),
    "right_click": (162, 89, 255),
    "vol_up":      (0, 200, 255),
    "vol_down":    (255, 80, 80),
    "idle":        (120, 120, 120),
}

def draw_landmarks(frame, lm_list, color):
    h, w = frame.shape[:2]
    for lm in lm_list:
        cx, cy = int(lm.x * w), int(lm.y * h)
        cv2.circle(frame, (cx, cy), 5, color, -1)
    # Draw simplified connections: finger bones
    bones = [
        (0,1),(1,2),(2,3),(3,4),
        (0,5),(5,6),(6,7),(7,8),
        (0,9),(9,10),(10,11),(11,12),
        (0,13),(13,14),(14,15),(15,16),
        (0,17),(17,18),(18,19),(19,20),
        (5,9),(9,13),(13,17),
    ]
    for a, b in bones:
        ax, ay = int(lm_list[a].x * w), int(lm_list[a].y * h)
        bx, by = int(lm_list[b].x * w), int(lm_list[b].y * h)
        cv2.line(frame, (ax, ay), (bx, by), color, 2)

def draw_hud(frame, gesture_label, action_triggered):
    h, w = frame.shape[:2]
    # Semi-transparent overlay bar
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, h-70), (w, h), (0,0,0), -1)
    cv2.addWeighted(overlay, 0.5, frame, 0.5, 0, frame)

    cv2.putText(frame, gesture_label,    (10, h-40), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (0,232,122), 2)
    cv2.putText(frame, action_triggered, (10, h-12), cv2.FONT_HERSHEY_SIMPLEX, 0.6,  (180,180,180), 1)
    cv2.putText(frame, "Press Q to quit", (w-180, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (100,100,100), 1)

# ── Main ─────────────────────────────────────────────────────────────────────
def main():
    base_opts = mp_python.BaseOptions(model_asset_path=MODEL_PATH)
    opts = mp_vision.HandLandmarkerOptions(
        base_options=base_opts,
        num_hands=1,
        min_hand_detection_confidence=0.6,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    landmarker = mp_vision.HandLandmarker.create_from_options(opts)
    print("[gesture] HandLandmarker ready.", flush=True)

    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("[gesture] WARNING: No webcam found. Running heartbeat mode.", flush=True)
        landmarker.close()
        while True:
            print("[gesture] Heartbeat — no webcam available.", flush=True)
            time.sleep(5)

    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    print("[gesture] Webcam open. Virtual mouse active — show hand to camera.", flush=True)

    last_print_time     = 0
    last_reported_g     = None
    action_triggered    = "–"

    while True:
        ret, frame = cap.read()
        if not ret:
            time.sleep(0.05)
            continue

        frame = cv2.flip(frame, 1)   # mirror so movement feels natural
        rgb   = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

        result = landmarker.detect(mp_img)

        gesture_name  = "idle"
        gesture_label = "No hand detected"
        action_triggered = "–"

        if result.hand_landmarks:
            lm = result.hand_landmarks[0]   # first hand
            gesture_name, gesture_label = classify_gesture(lm)
            color = COLORS.get(gesture_name, (120, 120, 120))

            # ── Execute action ───────────────────────────────────────────────
            if gesture_name == "mouse_move":
                sx, sy = cam_to_screen(lm[INDEX_TIP].x, lm[INDEX_TIP].y)
                smooth_move(sx, sy)
                action_triggered = f"→ Move ({int(sx)}, {int(sy)})"

            elif gesture_name == "left_click":
                do_click("left")
                action_triggered = "→ Left Click"

            elif gesture_name == "right_click":
                do_click("right")
                action_triggered = "→ Right Click"

            elif gesture_name == "vol_up":
                adjust_volume("up")
                action_triggered = "→ Volume ↑"

            elif gesture_name == "vol_down":
                adjust_volume("down")
                action_triggered = "→ Volume ↓"

            draw_landmarks(frame, lm, color)

        # ── Print status updates ─────────────────────────────────────────────
        now = time.time()
        if gesture_name != last_reported_g or (now - last_print_time) >= 3.0:
            print(f"[gesture] {gesture_label} {action_triggered}", flush=True)
            last_reported_g = gesture_name
            last_print_time = now

        draw_hud(frame, gesture_label, action_triggered)
        cv2.imshow("🖐️ Smart Gesture Virtual Mouse", frame)

        if cv2.waitKey(1) & 0xFF == ord('q'):
            print("[gesture] Quit requested.", flush=True)
            break

    cap.release()
    cv2.destroyAllWindows()
    landmarker.close()
    print("[gesture] Engine stopped cleanly.", flush=True)


if __name__ == "__main__":
    main()
