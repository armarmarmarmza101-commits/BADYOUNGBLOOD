"""
FiveM Auto Fishing - โปรแกรมหน้าต่าง (GUI)

ติดตั้ง:  pip install mss opencv-python numpy pydirectinput keyboard pillow
รัน:      python fishing_bot_gui.py
ทำ .exe:  pyinstaller --onefile --noconsole --uac-admin --name FishingBot fishing_bot_gui.py

ปุ่มลัด: F6 = เริ่ม/หยุด, F7 = หยุดและปล่อยปุ่ม Space ทันที
"""
import ctypes, json, os, sys, threading, time
import tkinter as tk
from tkinter import ttk

import cv2
import keyboard
import mss
import numpy as np
import pydirectinput
from PIL import Image, ImageTk

try:  # ให้พิกัดหน้าจอตรงกับพิกเซลจริงเมื่อใช้ Windows scaling
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

pydirectinput.PAUSE = 0

BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG = os.path.join(BASE, "fishing_config.json")

# สี HSV (OpenCV: H 0-179)
ORANGE_LO, ORANGE_HI = (5, 150, 170), (22, 255, 255)   # ปลา
GREEN_LO, GREEN_HI = (45, 100, 120), (80, 255, 255)    # แถบเขียว
MIN_FISH_AREA, MIN_GREEN_AREA = 12, 150

DEFAULTS = {"roi": None, "deadzone": 2.0, "kd": 8.0, "hz": 120}


# ---------------------------------------------------------------- ตรวจจับภาพ
def biggest_blob(mask, min_area, max_area=None, skip_side_touch=False):
    """คืน bounding box ของก้อนสีที่ใหญ่สุดที่ผ่านเงื่อนไข
    skip_side_touch: ข้ามก้อนที่ติดขอบซ้าย/ขวาของกรอบ (เช่น ขอบหลอดสีส้มทอง)"""
    h, w = mask.shape
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best, best_a = None, 0
    for c in cnts:
        a = cv2.contourArea(c)
        if a < min_area or (max_area and a > max_area):
            continue
        x, y, bw, bh = cv2.boundingRect(c)
        if skip_side_touch and (x <= 1 or x + bw >= w - 1):
            continue
        if a > best_a:
            best, best_a = (x, y, bw, bh), a
    return best


def detect(frame):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    k = np.ones((3, 3), np.uint8)
    fish_m = cv2.morphologyEx(cv2.inRange(hsv, ORANGE_LO, ORANGE_HI), cv2.MORPH_CLOSE, k)
    # ปลาทับอยู่บนแถบเขียว จึงรวม mask ปลาเข้าไปเพื่อไม่ให้แถบขาดเป็นสองท่อน
    green_m = cv2.inRange(hsv, GREEN_LO, GREEN_HI) | fish_m
    green_m = cv2.morphologyEx(green_m, cv2.MORPH_CLOSE, np.ones((9, 3), np.uint8))
    green_m = cv2.morphologyEx(green_m, cv2.MORPH_OPEN, k)
    return (biggest_blob(fish_m, MIN_FISH_AREA, 600, skip_side_touch=True),
            biggest_blob(green_m, MIN_GREEN_AREA))


# ---------------------------------------------------------------- โปรแกรมหลัก
class App:
    def __init__(self, root):
        self.root = root
        root.title("FiveM Auto Fishing v1")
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
        self.latest = None          # เฟรมตัวอย่างล่าสุด (BGR)
        self.status = "รอเลือกพื้นที่"
        self.show_preview = tk.BooleanVar(value=True)

        self._build_ui()
        self._start_worker()

        keyboard.add_hotkey("F6", self.toggle)
        keyboard.add_hotkey("F7", self.force_stop)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._poll()

    # ---------- UI
    def _build_ui(self):
        pad = {"padx": 10, "pady": 4}
        f = ttk.Frame(self.root, padding=8)
        f.grid()

        self.roi_lbl = ttk.Label(f, text="")
        self.roi_lbl.grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        ttk.Button(f, text="1) เลือกพื้นที่หลอดตกปลา", command=self.select_roi).grid(
            row=1, column=0, columnspan=2, sticky="ew", **pad)

        self.start_btn = ttk.Button(f, text="▶ เริ่ม (F6)", command=self.toggle)
        self.start_btn.grid(row=2, column=0, columnspan=2, sticky="ew", **pad)

        self.status_lbl = ttk.Label(f, text="", font=("Segoe UI", 10, "bold"))
        self.status_lbl.grid(row=3, column=0, columnspan=2, sticky="w", **pad)

        self._slider(f, 4, "ช่วงนิ่ง (Deadzone px)", "deadzone", 0, 20, 0.5)
        self._slider(f, 5, "ตัวหน่วง (KD)", "kd", 0, 20, 0.5)
        self._slider(f, 6, "ความถี่อ่านภาพ (Hz)", "hz", 30, 240, 10)

        ttk.Checkbutton(f, text="แสดงตัวอย่างภาพตรวจจับ", variable=self.show_preview).grid(
            row=7, column=0, columnspan=2, sticky="w", **pad)

        self.preview = ttk.Label(f)
        self.preview.grid(row=8, column=0, columnspan=2, **pad)

        ttk.Label(f, text="F6 เริ่ม/หยุด   F7 หยุดฉุกเฉิน", foreground="gray").grid(
            row=9, column=0, columnspan=2, **pad)
        self._refresh_roi_label()

    def _slider(self, parent, row, text, key, lo, hi, step):
        ttk.Label(parent, text=text).grid(row=row, column=0, sticky="w", padx=10)
        val = ttk.Label(parent, text=str(self.cfg[key]), width=5)
        val.grid(row=row, column=1, sticky="e", padx=10)

        def on_change(v, key=key, val=val):
            v = round(float(v) / step) * step
            self.cfg[key] = v
            val.config(text=f"{v:g}")
            self.save()

        s = ttk.Scale(parent, from_=lo, to=hi, orient="horizontal", length=260, command=on_change)
        s.set(self.cfg[key])
        s.grid(row=row + 100, column=0, columnspan=2, padx=10)

    def _refresh_roi_label(self):
        r = self.cfg["roi"]
        self.roi_lbl.config(
            text=f"พื้นที่: {r['width']}x{r['height']} @ ({r['left']},{r['top']})" if r
            else "พื้นที่: ยังไม่ได้เลือก")

    def save(self):
        try:
            json.dump(self.cfg, open(CONFIG, "w", encoding="utf-8"))
        except Exception:
            pass

    # ---------- เลือกพื้นที่
    def select_roi(self):
        self.enabled = False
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
                       text="ลากกรอบเฉพาะ 'ด้านในหลอด' (อย่าให้ติดขอบสีส้มทอง)   Esc = ยกเลิก")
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
                self._refresh_roi_label()
                self.status = "เลือกพื้นที่แล้ว กดเริ่มได้เลย"
            self.root.deiconify()

        def cancel(_e=None):
            top.destroy()
            self.root.deiconify()

        cv.bind("<ButtonPress-1>", press)
        cv.bind("<B1-Motion>", drag)
        cv.bind("<ButtonRelease-1>", release)
        top.bind("<Escape>", cancel)
        top.focus_force()

    # ---------- ควบคุม
    def toggle(self):
        if not self.cfg["roi"]:
            self.status = "ยังไม่ได้เลือกพื้นที่"
            return
        self.enabled = not self.enabled

    def force_stop(self):
        self.enabled = False

    def _hold(self, state):
        if state and not self.holding:
            pydirectinput.keyDown("space")
        elif not state and self.holding:
            pydirectinput.keyUp("space")
        self.holding = state

    def _start_worker(self):
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        prev_center, prev_t = None, 0.0
        last_fish_y, last_fish_t = None, 0.0
        was_enabled = False
        with mss.mss() as sct:
            while self.alive:
                t0 = time.time()
                roi = self.cfg["roi"]
                hz = max(10, self.cfg["hz"])

                if not roi or not (self.enabled or self.show_preview.get()):
                    self._hold(False)
                    time.sleep(0.05)
                    continue

                if self.enabled != was_enabled:      # เพิ่งสลับสถานะ
                    self._hold(False)
                    prev_center = None
                    was_enabled = self.enabled

                try:
                    frame = np.array(sct.grab(roi))[:, :, :3]
                except Exception as e:
                    self.status = f"จับภาพไม่ได้: {e}"
                    time.sleep(0.2)
                    continue

                fish, green = detect(frame)

                if self.enabled:
                    fh = frame.shape[0]
                    if fish:
                        last_fish_y, last_fish_t = fish[1] + fish[3] / 2, time.time()
                    elif green and last_fish_y is not None and time.time() - last_fish_t < 0.6:
                        # ปลาหลุดกรอบชั่วคราว (มักอยู่สุดขอบบน/ล่าง) -> ถือว่าอยู่ขอบฝั่งที่เห็นล่าสุด
                        fish = (0, 0, 0, 0)
                        last_fish_y = 0 if last_fish_y < fh / 2 else fh
                    if fish and green:
                        fish_y = last_fish_y
                        bar_c = green[1] + green[3] / 2
                        now = time.time()
                        vel = 0.0
                        if prev_center is not None and now > prev_t:
                            vel = (bar_c - prev_center) / (now - prev_t)
                        prev_center, prev_t = bar_c, now

                        # error > 0 = ปลาอยู่สูงกว่ากลางแถบ -> กด Space ดันแถบขึ้น
                        # ทำนายตำแหน่งแถบล่วงหน้า (แถบกำลังขึ้น vel<0 -> ลดแรงดัน กันพุ่งเกิน)
                        u = (bar_c - fish_y) + self.cfg["kd"] * (vel / hz)
                        dz = self.cfg["deadzone"]
                        if u > dz:
                            self._hold(True)
                        elif u < -dz:
                            self._hold(False)
                        self.status = (f"กำลังทำงาน | ปลา y={fish_y:.0f}  แถบ y={bar_c:.0f} | "
                                       f"{'กด Space' if self.holding else 'ปล่อย'}")
                    else:
                        self._hold(False)
                        prev_center = None
                        self.status = "กำลังทำงาน | ไม่พบปลา/แถบ (รอมินิเกม)"
                else:
                    self._hold(False)
                    self.status = "หยุดอยู่"

                if self.show_preview.get():
                    vis = frame.copy()
                    if fish:
                        x, y, w, h = fish
                        cv2.rectangle(vis, (x, y), (x + w, y + h), (0, 0, 255), 1)
                    if green:
                        x, y, w, h = green
                        cv2.rectangle(vis, (x, y), (x + w, y + h), (255, 255, 0), 1)
                    self.latest = vis

                time.sleep(max(0, 1.0 / hz - (time.time() - t0)))
        self._hold(False)

    # ---------- อัปเดตหน้าจอ
    def _poll(self):
        self.start_btn.config(text="■ หยุด (F6)" if self.enabled else "▶ เริ่ม (F6)")
        self.status_lbl.config(text=self.status)

        if self.show_preview.get() and self.latest is not None:
            vis = self.latest
            h, w = vis.shape[:2]
            s = min(300 / w, 360 / h)
            vis = cv2.resize(vis, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_NEAREST)
            img = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(vis, cv2.COLOR_BGR2RGB)))
            self.preview.config(image=img)
            self.preview.image = img
        elif not self.show_preview.get():
            self.preview.config(image="")
        self.root.after(60, self._poll)

    def on_close(self):
        self.enabled = False
        self.alive = False
        time.sleep(0.1)
        try:
            pydirectinput.keyUp("space")
            keyboard.unhook_all()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
