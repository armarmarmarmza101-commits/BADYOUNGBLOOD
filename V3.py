"""
FiveM Auto Fishing v3 (smooth lock)
- ตรวจจับ "รูปไอคอนปลา" ด้วย template matching (ไม่ล็อคสีปลา) + หาตำแหน่งระดับ sub-pixel
- กรองตำแหน่งปลา/แถบด้วย alpha-beta filter (ตำแหน่ง+ความเร็ว) ลดการสั่นของภาพ
- ควบคุมแบบ PD + PWM (กด/ปล่อยเป็นสัดส่วน) ล็อคปลาให้อยู่กลางแถบเขียวตอนปลานิ่งได้
- จัดการขอบบน/ล่าง: ปลาชิดขอบ -> แถบดันชิดขอบ ไม่สั่น, ไอคอนโดนตัด/หาย -> ใช้ค่าทำนาย

ปุ่มลัด: F6 = เริ่ม/หยุด, F7 = หยุดฉุกเฉิน, F8 = ซ่อน/แสดงหน้าต่างโปรแกรม
"""
import base64, collections, ctypes, json, math, os, sys, threading, time
import tkinter as tk
from tkinter import ttk

import cv2
import keyboard
import mss
import numpy as np
import pydirectinput
from PIL import Image, ImageTk

try:  # พิกัดหน้าจอตรงกับพิกเซลจริงเมื่อใช้ Windows scaling
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
try:  # ทำให้ time.sleep แม่นระดับ ~1ms (ค่าปกติของ Windows คือ ~15ms ซึ่งทำให้เครื่องที่ไม่มีโปรแกรมอื่นตั้งไว้ช้ากว่าเครื่องคุณ)
    ctypes.windll.winmm.timeBeginPeriod(1)
except Exception:
    pass
try:  # เพิ่มลำดับความสำคัญของโปรเซสเล็กน้อย (ABOVE_NORMAL)
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00008000)
except Exception:
    pass

try:
    import winsound
except Exception:
    winsound = None

pydirectinput.PAUSE = 0
pydirectinput.FAILSAFE = False

BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG = os.path.join(BASE, "fishing_config.json")
TEMPLATE_PATH = os.path.join(BASE, "fish_template.png")

# รูปปลาเริ่มต้น (ตัดจากหน้าจอ 1080p) - ถ้าเครื่องไหนจับไม่ติด ให้กดปุ่ม "เก็บรูปไอคอนปลา"
DEFAULT_FISH_B64 = "iVBORw0KGgoAAAANSUhEUgAAABUAAAAPCAIAAACEOBM8AAACw0lEQVQoFW3By29UZRjA4d/7ndsMc2amHXuhg6kiaGNFY1qdIkgaxQRdMJ1pCQsTr9GN/5G6NC6MSxdujCZGlkZ0gQQpGpnWFjp0Ovdz+16pgUQTn0dONzdAQEFAQUBBQEFAQUBBQEFAQUBBQOV085LwPxR8owUHERLLOCNVARQEEDlSqogYWWlsCA8oCA8EYk8U7HOTBGL3xnqrJ7+OfEBBIHxk7qXVN8b4cqa54Qqx5d+Knj6di89VzVMzeXFMOk42d/qf7xRi5V7EfUsX3vrwwgvXO1ZeXW8eD6KtJOhnkiggM4EuTWSrVa+Qc4Mw7/i+WtvtDtvd8fbAfrNNOzGnXv/g3PJie5jJaxvN9yb39rziLz13OzK+kUvzOjc7+eTCowiHFE1Gg263F9Efpu3W7vdtb6u6urh0NkpVzjYaF6eil48yyOT6vp3OmeVnq7nqcVyf+1RBdf+va7/d/vpGSm6i/ljv3p3hp628HHveeHlZWVsvOfZ8ZfzKvBcPIq9Snj02ZcpHUeWQ1TjSduvmbvfjK+1SMXzzlBtivvxDf9gPAKnVmwhlY89PxUv50cmFGfFyiEFBsyTJiIdisxt3R63OOAxMJefOh+5nm863nRyKrKyt849pL/1o9mDhiRJqUVQVtXc7WZD3jShpmvdQUKt3uuknf4Y3Iw+QWr0BgupimL4905ua9ALXqKKqKMOxtbmCCYLxQa/kJKoMk+zKrvlivwyIcaVWbwJFx74/Hz1TMa2d3nTZ8wwOh1Q1TdVaFZFESTN+6sh3/eJ27ABuEEqt3hA4MxG/c4KDzFzdGkUpJ8Os4qpBBVVLBqmVzaHZTd2fR/lW7PCQ1OqNQPTducHjFf+r23q150eW5UI07aSBsb5gVSM1fSu/x8GtyOO/5MWLa0dEL1cOrmXhjx3HIgoCCgJGsIqCgIKAgoCCgMLfJ0NUWD3TNcwAAAAASUVORK5CYII="

ACQ_THR = 0.45      # คะแนนขั้นต่ำตอนค้นหาทั้งกรอบ
TRACK_THR = 0.38    # คะแนนขั้นต่ำตอนตามต่อเนื่อง (ค้นเฉพาะใกล้ตำแหน่งเดิม)
SCALES = [0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.35, 1.5, 1.7, 2.0]
MIN_GREEN_AREA = 150

DEFAULTS = {"roi": None, "deadzone": 1.0, "look": 60.0, "hz": 120, "kp": 0.035, "pwm": 50, "start_hidden": False, "auto_roi": True}

WALL = 8.0          # ปลาอยู่ชิดขอบ -> ตั้งเป้าเลยขอบไป WALL px เพื่อให้แถบดันชิดขอบไว้
KI = 0.02           # ตัวเรียนรู้ค่า "ลอยนิ่ง" (duty ที่ทำให้แถบไม่ขึ้นไม่ลง)
I_MAX = 0.35


# ---------------------------------------------------------------- เครื่องมือเวลา
def precise_sleep(sec):
    end = time.perf_counter() + sec
    while True:
        rem = end - time.perf_counter()
        if rem <= 0:
            return
        if rem > 0.003:
            time.sleep(rem - 0.002)
        else:
            time.sleep(0)


# ---------------------------------------------------------------- ตรวจจับปลาด้วยรูปไอคอน
def load_default_template():
    data = np.frombuffer(base64.b64decode(DEFAULT_FISH_B64), np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def load_saved_template():
    try:
        if os.path.exists(TEMPLATE_PATH):
            img = cv2.imdecode(np.fromfile(TEMPLATE_PATH, np.uint8), cv2.IMREAD_COLOR)
            if img is not None and img.shape[0] >= 6 and img.shape[1] >= 6:
                return img
    except Exception:
        pass
    return None


class FishTracker:
    def __init__(self, tpl):
        self.tpl = tpl
        self.cache = {}
        self.scale = None
        self.last = None        # (center_y, time)
        self.last_full = -1.0

    def _scaled(self, s):
        t = self.cache.get(s)
        if t is None:
            th, tw = self.tpl.shape[:2]
            nw, nh = max(3, int(round(tw * s))), max(3, int(round(th * s)))
            t = cv2.resize(self.tpl, (nw, nh),
                           interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
            self.cache[s] = t
        return t

    @staticmethod
    def _score(img, t):
        if t.shape[0] > img.shape[0] or t.shape[1] > img.shape[1]:
            return -1.0, (0, 0)
        r = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED)
        r = np.nan_to_num(r, nan=-1.0, posinf=-1.0, neginf=-1.0)
        _, mx, _, loc = cv2.minMaxLoc(r)
        x, y = loc
        dy = 0.0            # หาจุดยอดระดับ sub-pixel ในแนวตั้ง (ลดการสั่นทีละพิกเซล)
        if 0 < y < r.shape[0] - 1:
            a, b, c = float(r[y - 1, x]), float(r[y, x]), float(r[y + 1, x])
            den = a - 2 * b + c
            if den < -1e-6:
                dy = max(-0.5, min(0.5, 0.5 * (a - c) / den))
        return float(mx), (x, y + dy)

    def find(self, frame, now):
        """คืน (x, y, w, h, score) ของไอคอนปลาในเฟรม หรือ None"""
        h = frame.shape[0]
        # 1) ตามต่อเนื่อง: ค้นเฉพาะแถบแคบรอบตำแหน่งเดิม ที่สเกลเดิม (เร็วมาก)
        if self.scale is not None and self.last is not None and now - self.last[1] < 0.5:
            t = self._scaled(self.scale)
            y0 = max(0, int(self.last[0] - 70 - t.shape[0] / 2))
            y1 = min(h, int(self.last[0] + 70 + t.shape[0] / 2))
            sc, loc = self._score(frame[y0:y1], t)
            c = self.last[0]
            near_edge = c < t.shape[0] * 1.2 or c > h - t.shape[0] * 1.2   # ไอคอนโดนตัดที่ขอบ -> ลดเกณฑ์
            if sc >= (TRACK_THR * 0.75 if near_edge else TRACK_THR):
                x, y = loc[0], loc[1] + y0
                self.last = (y + t.shape[0] / 2, now)
                return (x, y, t.shape[1], t.shape[0], sc)
        # 2) ค้นทั้งกรอบทุกสเกล (จำกัดความถี่เพื่อไม่ให้เครื่องช้าหน่วง)
        if now - self.last_full < 0.1:
            return None
        self.last_full = now
        best = (-1.0, None, None)
        for s in SCALES:
            t = self._scaled(s)
            sc, loc = self._score(frame, t)
            if sc > best[0]:
                best = (sc, loc, s)
        if best[0] >= ACQ_THR:
            sc, loc, s = best
            t = self._scaled(s)
            self.scale = s
            self.last = (loc[1] + t.shape[0] / 2, now)
            return (loc[0], loc[1], t.shape[1], t.shape[0], sc)
        self.last = None
        return None


def extract_fish(frame, x, y):
    """ตัดรูปปลารอบจุดที่คลิก (ใช้สีช่วยแค่ตอนตัดรูป ไม่ได้ใช้ตอนตรวจจับ)"""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (3, 110, 120), (25, 255, 255))
    m[:, :2] = 0
    m[:, -2:] = 0       # ตัดขอบซ้าย/ขวา กันขอบทองของหลอดไปรวมกับตัวปลา
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))   # ปิดรูเล็กๆ ไม่ขยายออกนอกตัวปลา
    n, labels, stats, _ = cv2.connectedComponentsWithStats(m)
    H, W = m.shape
    # หาพิกเซลสีส้มที่ใกล้จุดคลิกที่สุด (ภายใน 10px) แล้วใช้ก้อนที่มันอยู่
    R = 10
    ys, xs = np.nonzero(labels[max(0, y - R):y + R + 1, max(0, x - R):x + R + 1])
    if len(ys) == 0:
        return None
    ys, xs = ys + max(0, y - R), xs + max(0, x - R)
    i = int(np.argmin((ys - y) ** 2 + (xs - x) ** 2))
    lab = labels[ys[i], xs[i]]
    x0, y0, w, h, a = stats[lab]
    if a < 25 or h > 80 or h > 0.3 * H:     # ไม่ใช่ปลา (เช่น ติดขอบหลอด)
        return None
    crop = frame[y0:y0 + h, x0:x0 + w]
    return crop.copy() if crop.shape[0] >= 6 and crop.shape[1] >= 6 else None


# ---------------------------------------------------------------- ตรวจจับแถบเขียว
def biggest_box(mask, min_area):
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best, best_a = None, 0
    for c in cnts:
        a = cv2.contourArea(c)
        if a >= min_area and a > best_a:
            best, best_a = cv2.boundingRect(c), a
    return best


MIN_BAR_W = 12      # แถบเขียวต้องกว้างอย่างน้อยกี่พิกเซล (สาหร่ายก้นหลอด/ของตกแต่งแคบกว่านี้ จึงไม่ถูกนับเป็นแถบ)
MIN_BAR_H = 15
GAP_ROWS = 14       # ยอมให้แถบขาดช่วงได้กี่แถว (ปลาทับแถบ)


def detect_bar(frame, fish_box=None):
    """แถบเขียว = แถวที่มีพิกเซลเขียวเด่นกว่าแดง/น้ำเงิน 'เยอะและกว้างพอ' ต่อเนื่องกัน
    นับเป็นรายแถว จึงไม่โดนสาหร่าย/ของตกแต่งสีเขียวที่แคบกว่าแถบหลอก"""
    b, g, r = cv2.split(frame)
    g16 = g.astype(np.int16)
    m = ((g16 - r.astype(np.int16) > 25) & (g16 - b.astype(np.int16) > 14) & (g > 100))
    if fish_box is not None:           # ปลาทับแถบ -> เติมรูให้แถบต่อกัน
        x, y, w, h = [int(round(v)) for v in fish_box[:4]]
        x, y = max(0, x), max(0, y)
        sub = m[y:y + h, x:x + w]
        if sub.size and np.count_nonzero(sub) > 0.15 * sub.size:
            m[y:y + h, x:x + w] = True
    cnt = m.sum(axis=1)
    mx = int(cnt.max()) if cnt.size else 0
    if mx < MIN_BAR_W:
        return None
    idx = np.flatnonzero(cnt >= max(MIN_BAR_W, 0.6 * mx))
    if idx.size == 0:
        return None
    runs = np.split(idx, np.flatnonzero(np.diff(idx) > GAP_ROWS) + 1)
    run = max(runs, key=len)
    y0, y1 = int(run[0]), int(run[-1])
    if y1 - y0 + 1 < MIN_BAR_H:
        return None
    cols = np.flatnonzero(m[y0:y1 + 1].sum(axis=0) >= 0.3 * (y1 - y0 + 1))
    if cols.size == 0:
        return None
    return (int(cols[0]), y0, int(cols[-1] - cols[0] + 1), y1 - y0 + 1)


# ---------------------------------------------------------------- หาหลอดตกปลาอัตโนมัติ
def find_tube(frame):
    """หาหลอดตกปลาในภาพเต็มจอจากขอบสีทอง (กรอบสูงยาว 2 เสา) แล้วคืน (x, y, w, h) ของ 'ด้านใน' หลอด หรือ None
    ใช้ได้กับทุกความละเอียด/ขนาดหน้าต่าง เพราะอิงสัดส่วนของหลอด ไม่ใช่พิกัดตายตัว"""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hsv, (3, 110, 120), (25, 255, 255))
    merged = cv2.dilate(orange, np.ones((41, 5), np.uint8))      # เชื่อมข้อไม้ไผ่ที่ขาดเป็นท่อนให้เป็นก้อนเดียว
    n, labels, st, _ = cv2.connectedComponentsWithStats(merged)
    best = None
    for i in range(1, n):
        if st[i][3] < 100:
            continue
        ys, xs = np.nonzero((labels == i) & (orange > 0))            # ขอบเขตจริงของพิกเซลสีทอง (ไม่รวมส่วนที่ขยายออก)
        if ys.size == 0:
            continue
        x0, y0 = int(xs.min()), int(ys.min())
        w, h = int(xs.max()) - x0 + 1, int(ys.max()) - y0 + 1
        if h < 100 or h < 4 * w:
            continue
        # ดูเฉพาะช่วงกลางหลอด (ไม่มีม้วนสาย/ปะการังมากวน) หาคอลัมน์ที่เป็นขอบทอง
        ya, yb = y0 + int(0.3 * h), y0 + int(0.6 * h)
        band = orange[ya:yb, max(0, x0 - 4):x0 + w + 4]
        if band.size == 0:
            continue
        col = (band > 0).mean(axis=0) > 0.35
        idx = np.flatnonzero(col)
        if idx.size < 2:
            continue
        groups = np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)
        cx = (idx[0] + idx[-1]) / 2.0                                  # กึ่งกลางหลอด
        left = [g for g in groups if g[-1] < cx]
        right = [g for g in groups if g[0] > cx]
        if not left or not right:
            continue
        L, R = left[-1], right[0]                                      # เสาขอบด้านในสุดของซ้าย/ขวา (ข้ามเส้นขอบนอก)
        off = max(0, x0 - 4)
        il, ir = off + int(L[-1]) + 1, off + int(R[0]) - 1          # ขอบในซ้าย/ขวา
        iw = ir - il + 1
        if not (0.04 * h <= iw <= 0.16 * h):                         # สัดส่วนกว้าง:สูงของหลอด
            continue
        top, bot = y0 + int(round(0.022 * h)), y0 + int(round(0.965 * h))
        inner = frame[top:bot, il:ir + 1]
        if inner.size == 0:
            continue
        ib, ig, ir_ = [inner[:, :, k].astype(np.int16) for k in range(3)]
        teal = ((ib - ir_ > 15) & (ig - ir_ > 10)).mean()            # ด้านในหลอดเป็นสีเขียวอมฟ้าเข้ม
        if teal < 0.35:
            continue
        score = h * teal
        if best is None or score > best[0]:
            best = (score, (il + 1, top, max(8, iw - 2), bot - top))
    return None if best is None else best[1]


# ---------------------------------------------------------------- ตัวกรอง + ตัวควบคุม
class Smoother:
    """alpha-beta filter: ประมาณตำแหน่งและความเร็ว (px, px/วินาที) จากค่าที่วัดมีสัญญาณรบกวน"""
    def __init__(self, alpha=0.55, beta=0.12, max_jump=90.0):
        self.alpha, self.beta, self.max_jump = alpha, beta, max_jump
        self.reset()

    def reset(self):
        self.x, self.v, self.t = None, 0.0, 0.0

    def update(self, z, t):
        if self.x is None or t - self.t > 0.3 or abs(z - self.predict(t)) > self.max_jump:
            self.x, self.v, self.t = float(z), 0.0, t
            return
        dt = max(1e-3, t - self.t)
        xp = self.x + self.v * dt
        r = z - xp
        self.x = xp + self.alpha * r
        self.v = max(-1500.0, min(1500.0, self.v + self.beta * r / dt))
        self.t = t

    def predict(self, t):
        return self.x + self.v * min(max(0.0, t - self.t), 0.05)


def bar_center(bar, fh, hs):
    """กึ่งกลางแถบ โดยใช้ความสูงแถบที่เสถียร (median) ชดเชยตอนแถบชิด/โดนตัดที่ขอบกรอบ -> ค่าไม่กระโดด"""
    _, y, _, h = bar
    top, bot = y <= 1, y + h >= fh - 1
    if not top and not bot:
        hs.append(h)
    bh = max(float(np.median(hs)) if len(hs) >= 5 else float(h), float(h))
    if top and not bot:
        c = y + h - bh / 2
    elif bot and not top:
        c = y + bh / 2
    else:
        c = y + h / 2
    return c, bh


class BarController:
    """PD (มองล่วงหน้า) + ตัวเรียนรู้ค่าลอยนิ่ง -> ได้ duty 0..1 แล้วแปลงเป็นกด/ปล่อยแบบ PWM
    ห่างปลามาก = กด/ปล่อยเต็ม (เร็ว)  |  ใกล้ปลา = กดบ้างปล่อยบ้างให้แถบนิ่งตรงกลาง"""
    def __init__(self):
        self.integ = 0.0

    def reset(self):
        self.integ = 0.0

    def step(self, now, dt, bar_x, bar_v, fish_pos, fish_vel, fh, bar_h, cfg):
        half = bar_h / 2 if bar_h else 0.0
        look = cfg["look"] / 1000.0
        target, fv, clamped = fish_pos, fish_vel, False
        if half > 0:                      # กึ่งกลางแถบไปได้แค่ [half, fh-half]
            if fish_pos < half:
                target, fv, clamped = half - WALL, 0.0, True
            elif fish_pos > fh - half:
                target, fv, clamped = fh - half + WALL, 0.0, True
        # error > 0 = แถบอยู่ต่ำกว่าเป้า -> ต้องกดขึ้น (รวมความเร็วสัมพัทธ์ x เวลามองล่วงหน้า)
        e = (bar_x - target) + (bar_v - fv) * look
        dz = cfg["deadzone"]
        ed = 0.0 if abs(e) <= dz else e - math.copysign(dz, e)
        if not clamped and abs(ed) < 25:
            self.integ = max(-I_MAX, min(I_MAX, self.integ + KI * ed * dt))
        duty = max(0.0, min(1.0, 0.5 + self.integ + cfg["kp"] * ed))
        period = max(0.02, cfg["pwm"] / 1000.0)
        if duty >= 0.96:
            want = True
        elif duty <= 0.04:
            want = False
        else:
            want = (now % period) / period < duty
        return want, target, duty


# ---------------------------------------------------------------- โปรแกรมหลัก
class App:
    def __init__(self, root):
        self.root = root
        root.title("FiveM Auto Fishing v3")
        root.resizable(False, False)

        self.cfg = dict(DEFAULTS)
        if os.path.exists(CONFIG):
            try:
                self.cfg.update(json.load(open(CONFIG, encoding="utf-8")))
            except Exception:
                pass

        self.enabled = False
        self.alive = True
        self.holding = False
        self.latest = None
        self.status = "รอเลือกพื้นที่"
        self.fps = 0
        self.preview_on = True
        self.hidden = False
        self.toggle_window_req = False
        self.roi_dirty = False
        self.show_preview = tk.BooleanVar(value=True)
        self.show_preview.trace_add("write", lambda *a: setattr(self, "preview_on", self.show_preview.get()))

        self.own_template = load_saved_template()
        self.tracker = FishTracker(self.own_template if self.own_template is not None
                                   else load_default_template())

        self._build_ui()
        threading.Thread(target=self._worker, daemon=True).start()

        keyboard.add_hotkey("F6", self.toggle)
        keyboard.add_hotkey("F7", self.force_stop)
        keyboard.add_hotkey("F8", self._request_toggle_window)
        if self.cfg.get("start_hidden"):
            self.hidden = True
            root.withdraw()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._poll()

    # ---------- UI
    def _build_ui(self):
        pad = {"padx": 10, "pady": 4}
        f = ttk.Frame(self.root, padding=8)
        f.grid()

        self.roi_lbl = ttk.Label(f, text="")
        self.roi_lbl.grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        self.auto_var = tk.BooleanVar(value=bool(self.cfg.get("auto_roi")))
        ttk.Checkbutton(f, text="หาหลอดตกปลาอัตโนมัติ (แนะนำ)", variable=self.auto_var,
                        command=self._on_auto_toggle).grid(row=1, column=0, columnspan=2, sticky="w", **pad)
        ttk.Button(f, text="เลือกพื้นที่หลอดเอง (ปิดโหมดอัตโนมัติ)", command=self.select_roi).grid(
            row=20, column=0, columnspan=2, sticky="ew", **pad)

        self.tpl_lbl = ttk.Label(f, text="")
        self.tpl_lbl.grid(row=2, column=0, columnspan=2, sticky="w", **pad)
        ttk.Button(f, text="2) เก็บรูปไอคอนปลา (คลิกที่ตัวปลา)", command=self.capture_template).grid(
            row=3, column=0, sticky="ew", padx=10, pady=2)
        ttk.Button(f, text="ใช้รูปเริ่มต้น", command=self.reset_template).grid(
            row=3, column=1, sticky="ew", padx=10, pady=2)

        self.start_btn = ttk.Button(f, text="▶ เริ่ม (F6)", command=self.toggle)
        self.start_btn.grid(row=4, column=0, columnspan=2, sticky="ew", **pad)

        self.status_lbl = ttk.Label(f, text="", font=("Segoe UI", 10, "bold"), wraplength=330)
        self.status_lbl.grid(row=5, column=0, columnspan=2, sticky="w", **pad)

        self._slider(f, 6, "ช่วงนิ่ง (Deadzone px)", "deadzone", 0, 20, 0.5)
        self._slider(f, 8, "มองล่วงหน้า (ms)", "look", 0, 200, 5)
        self._slider(f, 10, "ความถี่อ่านภาพ (Hz)", "hz", 30, 240, 10)
        self._slider(f, 12, "แรงดึงเข้ากลาง (Kp)  สั่น->ลด / ตามไม่ทัน->เพิ่ม", "kp", 0.01, 0.12, 0.005)
        self._slider(f, 14, "คาบกด-ปล่อย (ms)  ต่ำ=เนียน", "pwm", 20, 100, 5)

        ttk.Checkbutton(f, text="แสดงตัวอย่างภาพตรวจจับ (เส้นเขียว = เป้าหมาย)", variable=self.show_preview).grid(
            row=16, column=0, columnspan=2, sticky="w", **pad)
        self.preview = ttk.Label(f)
        self.preview.grid(row=17, column=0, columnspan=2, **pad)
        self.hide_var = tk.BooleanVar(value=bool(self.cfg.get("start_hidden")))
        ttk.Checkbutton(f, text="เปิดโปรแกรมมาแบบซ่อน (กด F8 เพื่อเรียกหน้าต่าง)", variable=self.hide_var,
                        command=self._save_hide_pref).grid(row=18, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(f, text="F6 เริ่ม/หยุด   F7 หยุดฉุกเฉิน   F8 ซ่อน/แสดง", foreground="gray").grid(
            row=19, column=0, columnspan=2, **pad)
        self._refresh_labels()

    def _slider(self, parent, row, text, key, lo, hi, step):
        ttk.Label(parent, text=text).grid(row=row, column=0, sticky="w", padx=10)
        val = ttk.Label(parent, text=f"{self.cfg[key]:g}", width=5)
        val.grid(row=row, column=1, sticky="e", padx=10)

        def on_change(v, key=key, val=val):
            v = round(float(v) / step) * step
            self.cfg[key] = v
            val.config(text=f"{v:g}")
            self.save()

        s = ttk.Scale(parent, from_=lo, to=hi, orient="horizontal", length=300, command=on_change)
        s.set(self.cfg[key])
        s.grid(row=row + 1, column=0, columnspan=2, padx=10)

    def _refresh_labels(self):
        r = self.cfg["roi"]
        self.roi_lbl.config(
            text=(f"พื้นที่{' (อัตโนมัติ)' if self.cfg.get('auto_roi') else ''}: "
                  f"{r['width']}x{r['height']} @ ({r['left']},{r['top']})") if r
            else ("พื้นที่: รอเจอหลอดตกปลาบนจอ..." if self.cfg.get("auto_roi") else "พื้นที่: ยังไม่ได้เลือก"))
        if self.own_template is not None:
            h, w = self.own_template.shape[:2]
            self.tpl_lbl.config(text=f"ไอคอนปลา: รูปของคุณ ({w}x{h})")
        else:
            self.tpl_lbl.config(text="ไอคอนปลา: รูปเริ่มต้น")

    def save(self):
        try:
            json.dump(self.cfg, open(CONFIG, "w", encoding="utf-8"))
        except Exception:
            pass

    # ---------- เลือกพื้นที่
    def select_roi(self):
        self.enabled = False
        self.cfg["auto_roi"] = False
        self.auto_var.set(False)
        self.root.withdraw()
        self.root.after(300, self._do_select)

    def _do_select(self):
        with mss.mss() as s:
            mon = s.monitors[1]
            shot = s.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.rgb)

        top = tk.Toplevel(self.root)
        top.attributes("-fullscreen", True)
        top.attributes("-topmost", True)
        top.update_idletasks()
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        scale_x, scale_y = img.width / sw, img.height / sh
        photo = ImageTk.PhotoImage(img.resize((sw, sh)))

        cv = tk.Canvas(top, width=sw, height=sh, highlightthickness=0, cursor="cross")
        cv.pack()
        cv.create_image(0, 0, image=photo, anchor="nw")
        cv.create_text(sw // 2, 30, fill="yellow", font=("Segoe UI", 16, "bold"),
                       text="ลากกรอบเฉพาะ 'ด้านในหลอด' ให้เห็นปลาตลอดช่วง (อย่าให้ติดขอบทอง)   Esc = ยกเลิก")
        cv.image = photo
        state = {"x": 0, "y": 0, "rect": None}

        def press(e):
            state["x"], state["y"] = e.x, e.y
            state["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline="red", width=2)

        def drag(e):
            cv.coords(state["rect"], state["x"], state["y"], e.x, e.y)

        def release(e):
            x0, x1 = sorted((state["x"], e.x))
            y0, y1 = sorted((state["y"], e.y))
            top.destroy()
            if x1 - x0 > 5 and y1 - y0 > 20:
                self.cfg["roi"] = {
                    "left": int(mon["left"] + x0 * scale_x), "top": int(mon["top"] + y0 * scale_y),
                    "width": int((x1 - x0) * scale_x), "height": int((y1 - y0) * scale_y)}
                self.save()
                self._refresh_labels()
                self.tracker.scale = None
                self.status = "เลือกพื้นที่แล้ว (ถ้าจับปลาไม่ติด กด 'เก็บรูปไอคอนปลา')"
            self.root.deiconify()

        def cancel(_e=None):
            top.destroy()
            self.root.deiconify()

        cv.bind("<ButtonPress-1>", press)
        cv.bind("<B1-Motion>", drag)
        cv.bind("<ButtonRelease-1>", release)
        top.bind("<Escape>", cancel)
        top.focus_force()

    # ---------- เก็บรูปไอคอนปลา
    def capture_template(self):
        if not self.cfg["roi"]:
            self.status = "เลือกพื้นที่หลอดก่อน แล้วเปิดมินิเกมให้เห็นปลา"
            return
        self.enabled = False
        self.root.withdraw()
        self.root.after(400, self._do_capture)

    def _do_capture(self):
        with mss.mss() as s:
            frame = np.array(s.grab(self.cfg["roi"]))[:, :, :3].copy()
        top = tk.Toplevel(self.root)
        top.attributes("-topmost", True)
        top.title("คลิกที่ตัวปลา")
        sh = top.winfo_screenheight()
        k = max(1, min(8, (sh - 160) // frame.shape[0]))
        big = cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST)
        photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(big, cv2.COLOR_BGR2RGB)))
        lbl = ttk.Label(top, text="คลิกที่ 'ตัวปลา' 1 ครั้ง (Esc = ยกเลิก)", font=("Segoe UI", 10, "bold"))
        lbl.pack(padx=10, pady=6)
        cv = tk.Canvas(top, width=max(big.shape[1], 330), height=big.shape[0], highlightthickness=0, cursor="cross")
        cv.pack()
        cv.create_image(0, 0, image=photo, anchor="nw")
        cv.image = photo

        def finish():
            top.destroy()
            self.root.deiconify()

        def on_click(e):
            crop = extract_fish(frame, int(e.x / k), int(e.y / k))
            if crop is None:
                lbl.config(text="คลิกไม่โดนตัวปลา ลองใหม่ (คลิกตรงตัวสีส้ม)")
                return
            try:
                ok, buf = cv2.imencode(".png", crop)
                open(TEMPLATE_PATH, "wb").write(buf.tobytes())
            except Exception:
                pass
            self.own_template = crop
            self.tracker = FishTracker(crop)
            self._refresh_labels()
            self.status = f"เก็บรูปปลาแล้ว ({crop.shape[1]}x{crop.shape[0]})"
            finish()

        cv.bind("<ButtonPress-1>", on_click)
        top.bind("<Escape>", lambda e: finish())
        top.protocol("WM_DELETE_WINDOW", finish)
        top.focus_force()

    def reset_template(self):
        self.own_template = None
        try:
            if os.path.exists(TEMPLATE_PATH):
                os.remove(TEMPLATE_PATH)
        except Exception:
            pass
        self.tracker = FishTracker(load_default_template())
        self._refresh_labels()
        self.status = "ใช้รูปปลาเริ่มต้น"

    # ---------- ควบคุม
    def _on_auto_toggle(self):
        self.cfg["auto_roi"] = bool(self.auto_var.get())
        self.save()
        self._refresh_labels()

    def _save_hide_pref(self):
        self.cfg["start_hidden"] = bool(self.hide_var.get())
        self.save()

    def _request_toggle_window(self):       # เรียกจากเธรดคีย์บอร์ด -> ให้เธรดหลักของ Tk ทำจริงใน _poll
        self.toggle_window_req = True

    def _apply_window_toggle(self):
        if self.hidden:
            self.root.deiconify()
            self.root.lift()
            self.hidden = False
        else:
            self.root.withdraw()
            self.hidden = True

    @staticmethod
    def _beep(freq):
        if winsound:
            threading.Thread(target=lambda: winsound.Beep(freq, 70), daemon=True).start()

    def toggle(self):
        if not self.cfg["roi"] and not self.cfg.get("auto_roi"):
            self.status = "ยังไม่ได้เลือกพื้นที่"
            self._beep(400)
            return
        self.enabled = not self.enabled
        self._beep(1200 if self.enabled else 600)      # ซ่อนหน้าต่างอยู่ก็รู้สถานะจากเสียง (สูง=เริ่ม ต่ำ=หยุด)

    def force_stop(self):
        if self.enabled:
            self._beep(600)
        self.enabled = False

    def _hold(self, state):
        if state and not self.holding:
            pydirectinput.keyDown("space")
        elif not state and self.holding:
            pydirectinput.keyUp("space")
        self.holding = state

    def _auto_find(self, sct):
        """ค้นทุกจอหาหลอดตกปลา คืนค่า ROI (พิกัดจอจริง) หรือ None"""
        for mon in sct.monitors[1:]:
            try:
                shot = np.ascontiguousarray(np.array(sct.grab(mon))[:, :, :3])
            except Exception:
                continue
            r = find_tube(shot)
            if r:
                return {"left": int(mon["left"] + r[0]), "top": int(mon["top"] + r[1]),
                        "width": int(r[2]), "height": int(r[3])}
        return None

    def _worker(self):
        fish_f, bar_f, ctrl = Smoother(), Smoother(), BarController()
        bar_hs = collections.deque(maxlen=40)
        bar_h = None
        last_fish_seen = 0.0
        last_any, last_search = 0.0, 0.0     # last_any = ครั้งล่าสุดที่เห็นปลา/แถบ/หลอด
        was_enabled = False
        prev_now = time.perf_counter()
        loops, fps_t, prev_vis = 0, prev_now, 0.0
        with mss.mss() as sct:
            while self.alive:
                t0 = time.perf_counter()
                hz = max(10, self.cfg["hz"])
                need = self.enabled or (self.preview_on and not self.hidden)

                # ----- หาหลอดอัตโนมัติ: ตอนยังไม่มีพื้นที่ หรือไม่เห็นอะไรเกิน 1.5 วิ (มินิเกมจบ/หลอดย้าย)
                if self.cfg.get("auto_roi") and need and (self.cfg["roi"] is None or t0 - last_any > 1.5) \
                        and t0 - last_search > 0.4:
                    last_search = t0
                    found = self._auto_find(sct)
                    if found:
                        last_any = t0
                        old = self.cfg["roi"]
                        if old is None or any(abs(found[k] - old[k]) > 3 for k in found):
                            self.cfg["roi"] = found
                            self.tracker.scale = None
                            fish_f.reset(); bar_f.reset(); ctrl.reset(); bar_hs.clear(); bar_h = None
                            self.roi_dirty = True
                            self.save()
                roi = self.cfg["roi"]
                if self.cfg.get("auto_roi") and need and roi is None:
                    self._hold(False)
                    self.status = "กำลังหาหลอดตกปลาบนจอ... (เปิดมินิเกมให้เห็นหลอด)"
                    time.sleep(0.1)
                    continue

                if not roi or not (self.enabled or (self.preview_on and not self.hidden)):
                    self._hold(False)
                    time.sleep(0.05)
                    continue

                if self.enabled != was_enabled:
                    self._hold(False)
                    fish_f.reset(); bar_f.reset(); ctrl.reset(); bar_hs.clear(); bar_h = None
                    was_enabled = self.enabled

                try:
                    frame = np.ascontiguousarray(np.array(sct.grab(roi))[:, :, :3])
                except Exception as e:
                    self.status = f"จับภาพไม่ได้: {e}"
                    time.sleep(0.2)
                    continue

                now = time.perf_counter()
                dt = min(0.1, max(1e-3, now - prev_now))
                prev_now = now
                fish = self.tracker.find(frame, now)
                bar = detect_bar(frame, fish)
                fh = frame.shape[0]
                target_vis = None

                if fish or bar:
                    last_any = now
                if self.enabled:
                    if bar:
                        bc, bar_h = bar_center(bar, fh, bar_hs)
                        bar_f.update(bc, now)
                    if fish:
                        fish_f.update(fish[1] + fish[3] / 2, now)
                        last_fish_seen = now
                    # แถบหายแว้บเดียว (<0.1 วิ) ใช้ค่าที่ทำนายต่อ
                    bar_ok = bar_f.x is not None and now - bar_f.t < 0.1

                    fish_pos = fish_vel = None
                    if fish_f.x is not None:
                        age = now - last_fish_seen
                        half = bar_h / 2 if bar_h else fh * 0.15
                        if age < 0.03:
                            fish_pos, fish_vel = fish_f.x, fish_f.v
                        elif age < 0.6 and bar_ok:
                            # ไอคอนหายชั่วคราว: ถ้าหายตอนอยู่ชิดขอบ -> ถือว่าอยู่ขอบนั้น, ไม่งั้นทำนายต่อสั้นๆ
                            if fish_f.x <= half + 12:
                                fish_pos, fish_vel = 0.0, 0.0
                            elif fish_f.x >= fh - half - 12:
                                fish_pos, fish_vel = float(fh), 0.0
                            else:
                                fish_pos = fish_f.x + fish_f.v * min(age, 0.15)
                                fish_vel = fish_f.v * 0.5

                    if fish_pos is not None and bar_ok:
                        want, target_vis, duty = ctrl.step(
                            now, dt, bar_f.predict(now), bar_f.v, fish_pos, fish_vel, fh, bar_h, self.cfg)
                        self._hold(want)
                        self.status = (f"ทำงาน | ปลา {fish_pos:.0f}  แถบ {bar_f.x:.0f} | "
                                       f"duty {duty:.2f} | {self.fps} รอบ/วิ")
                    else:
                        self._hold(False)
                        if bar and not fish:
                            self.status = "ทำงาน | เจอแถบแต่ไม่เจอไอคอนปลา -> กด 'เก็บรูปไอคอนปลา'"
                        else:
                            self.status = f"ทำงาน | รอมินิเกม | {self.fps} รอบ/วิ"
                else:
                    self._hold(False)
                    self.status = f"หยุดอยู่ | {self.fps} รอบ/วิ"

                if self.preview_on and not self.hidden and now - prev_vis > 0.08:   # วาดตัวอย่าง ~12 ครั้ง/วิ พอ
                    prev_vis = now
                    vis = frame.copy()
                    if fish:
                        x, y, w, h = [int(v) for v in fish[:4]]
                        cv2.rectangle(vis, (x, y), (x + w, y + h), (0, 0, 255), 1)
                    if bar:
                        x, y, w, h = bar
                        cv2.rectangle(vis, (x, y), (x + w, y + h), (255, 255, 0), 1)
                    if target_vis is not None:          # เส้นเขียว = ตำแหน่งที่แถบพยายามเอากึ่งกลางไปอยู่
                        ty = int(round(max(0, min(fh - 1, target_vis))))
                        cv2.line(vis, (0, ty), (vis.shape[1] - 1, ty), (0, 255, 0), 1)
                    self.latest = vis

                loops += 1
                if now - fps_t >= 1.0:
                    self.fps = int(loops / (now - fps_t))
                    loops, fps_t = 0, now

                precise_sleep(1.0 / hz - (time.perf_counter() - t0))
        self._hold(False)

    # ---------- อัปเดตหน้าจอ
    def _poll(self):
        if self.roi_dirty:
            self.roi_dirty = False
            self._refresh_labels()
        if self.toggle_window_req:
            self.toggle_window_req = False
            self._apply_window_toggle()
        if self.hidden:
            self.root.after(120, self._poll)
            return
        self.start_btn.config(text="■ หยุด (F6)" if self.enabled else "▶ เริ่ม (F6)")
        self.status_lbl.config(text=self.status)
        if self.preview_on and self.latest is not None:
            vis = self.latest
            h, w = vis.shape[:2]
            s = min(300 / w, 360 / h)
            vis = cv2.resize(vis, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_NEAREST)
            img = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(vis, cv2.COLOR_BGR2RGB)))
            self.preview.config(image=img)
            self.preview.image = img
        elif not self.preview_on:
            self.preview.config(image="")
        self.root.after(80, self._poll)

    def on_close(self):
        self.enabled = False
        self.alive = False
        time.sleep(0.1)
        try:
            pydirectinput.keyUp("space")
            keyboard.unhook_all()
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
