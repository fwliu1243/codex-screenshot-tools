"""One-shot Windows screenshot selector. stdout is a single JSON result."""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import io
import json
import sys


def normalize_box(start, end, width, height):
    x1, x2 = sorted((max(0, min(width, int(start[0]))), max(0, min(width, int(end[0])))))
    y1, y2 = sorted((max(0, min(height, int(start[1]))), max(0, min(height, int(end[1])))))
    return x1, y1, x2, y2


def toolbar_position(box, panel_size, bounds, gap=8):
    """Place beside the lower-right corner, flip above when space is tight."""
    left, top, right, bottom = bounds
    panel_width, panel_height = panel_size
    min_x, min_y = left + gap, top + gap
    max_x = max(min_x, right - panel_width - gap)
    max_y = max(min_y, bottom - panel_height - gap)
    x = min(max(box[2] - panel_width, min_x), max_x)
    y = box[3] + gap
    if y + panel_height > bottom - gap:
        y = box[1] - panel_height - gap
    return x, min(max(y, min_y), max_y)


def self_test():
    from PIL import Image
    assert normalize_box((90, 70), (-5, 10), 80, 60) == (0, 10, 80, 60)
    assert normalize_box((10, 15), (30, 35), 80, 60) == (10, 15, 30, 35)
    image = Image.new('RGB', (80, 60), '#12ab34')
    crop = image.crop(normalize_box((30, 35), (10, 15), 80, 60))
    assert crop.size == (20, 20) and crop.getpixel((0, 0)) == (18, 171, 52)
    assert toolbar_position((100, 100, 500, 400), (180, 40), (0, 0, 1920, 1080)) == (320, 408)
    assert toolbar_position((100, 900, 500, 1070), (180, 40), (0, 0, 1920, 1080)) == (320, 852)
    assert toolbar_position((0, 0, 20, 20), (180, 40), (0, 0, 1920, 1080)) == (8, 28)
    # Every extreme selection keeps the toolbar on the chosen monitor.
    for bounds in [(0, 0, 1920, 1080), (1920, 0, 3200, 1024)]:
        l, t, r, b = bounds
        for box in [(l,t,r,b), (l,t,l+3,t+3), (r-3,b-3,r,b)]:
            x, y = toolbar_position(box, (180, 40), bounds)
            assert l <= x and t <= y and x+180 <= r and y+40 <= b
    print(json.dumps({'ok': True, 'checks': 12}))


def capture(output_path=None, target_window=None):
    import tkinter as tk
    from PIL import Image, ImageEnhance, ImageGrab, ImageTk

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            user32.SetProcessDPIAware()

    previous = target_window or user32.GetForegroundWindow()
    left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    width, height = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    if width*height > 100_000_000:
        raise RuntimeError('屏幕总分辨率过大，请减少显示器后重试')
    frozen = ImageGrab.grab(all_screens=True).convert('RGB')
    width, height = frozen.size
    root = tk.Tk()
    root.withdraw()
    root.overrideredirect(True)
    root.attributes('-topmost', True)
    # Tk supports signed geometry offsets poorly for negative virtual-screen origins;
    # SetWindowPos below provides exact placement on multi-monitor desktops.
    root.geometry(f'{width}x{height}+0+0')
    root.title('Codex 截图')
    root.configure(bg='#151619')
    canvas = tk.Canvas(root, width=width, height=height, bd=0, highlightthickness=0, cursor='crosshair')
    canvas.pack(fill='both', expand=True)
    dim = ImageTk.PhotoImage(ImageEnhance.Brightness(frozen).enhance(.40), master=root)
    canvas.create_image(0, 0, image=dim, anchor='nw')
    hint = tk.Label(root, text='拖动框选截图  ·  Esc 取消', fg='white', bg='#202124', padx=14, pady=9, font=('Microsoft YaHei UI', 11))
    hint.place(relx=.5, y=16, anchor='n')
    panel = tk.Frame(root, bg='#202124', padx=5, pady=5)
    # Keep native monitor boundaries in screenshot-relative coordinates, so the
    # toolbar stays beside a selection even on screens with different origins.
    monitor_bounds = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    @enum_proc
    def collect_monitor(monitor, dc, rect, data):
        r = rect.contents
        monitor_bounds.append((r.left-left, r.top-top, r.right-left, r.bottom-top))
        return True
    user32.EnumDisplayMonitors(None, None, collect_monitor, 0)
    state = {'start': None, 'box': None, 'result': {'cancelled': True}, 'crop': None}

    def close():
        root.destroy()

    def insert(event=None):
        box = state['box']
        if not box or box[2] - box[0] < 2 or box[3] - box[1] < 2:
            return
        if output_path:
            frozen.crop(box).save(output_path, 'PNG')
            state['result'] = {'imagePath': str(output_path)}
        else:
            output = io.BytesIO()
            frozen.crop(box).save(output, 'PNG')
            state['result'] = {'dataUrl': 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')}
        close()

    tk.Button(panel, text='取消', command=close, bg='#44464a', fg='white', relief='flat', padx=15, pady=4, cursor='hand2', font=('Microsoft YaHei UI', 10)).pack(side='left', padx=3)
    tk.Button(panel, text='确定', command=insert, bg='#2f6fed', fg='white', relief='flat', padx=15, pady=4, cursor='hand2', font=('Microsoft YaHei UI', 10)).pack(side='left', padx=3)

    def show_toolbar():
        box = state['box']
        if not box or box[2]-box[0] < 2 or box[3]-box[1] < 2:
            panel.place_forget()
            return
        root.update_idletasks()
        # The monitor under the selection's bottom-right corner owns the panel.
        bounds = next((r for r in monitor_bounds if r[0] <= box[2]-1 < r[2] and r[1] <= box[3]-1 < r[3]), (0, 0, width, height))
        x, y = toolbar_position(box, (panel.winfo_reqwidth(), panel.winfo_reqheight()), bounds)
        panel.place(x=x, y=y)
        panel.lift()

    def redraw():
        canvas.delete('selection')
        box = state['box']
        if not box or box[0] == box[2] or box[1] == box[3]:
            return
        state['crop'] = ImageTk.PhotoImage(frozen.crop(box), master=root)
        canvas.create_image(box[0], box[1], image=state['crop'], anchor='nw', tags='selection')
        canvas.create_rectangle(*box, outline='#48a6ff', width=2, tags='selection')
        text = f'{box[2]-box[0]} × {box[3]-box[1]}'
        canvas.create_text(box[0] + 4, max(12, box[1]-12), text=text, anchor='w', fill='white', font=('Microsoft YaHei UI', 10), tags='selection')

    def start(event):
        panel.place_forget()
        hint.place_forget()
        state['start'] = event.x, event.y
        state['box'] = normalize_box(state['start'], state['start'], width, height)
        redraw()

    def move(event):
        if state['start'] is not None:
            state['box'] = normalize_box(state['start'], (event.x, event.y), width, height)
            redraw()

    def finish(event):
        move(event)
        state['start'] = None
        show_toolbar()

    canvas.bind('<ButtonPress-1>', start)
    canvas.bind('<B1-Motion>', move)
    canvas.bind('<ButtonRelease-1>', finish)
    root.bind('<Return>', insert)
    root.bind('<Escape>', lambda event: close())
    root.protocol('WM_DELETE_WINDOW', close)
    # Close gracefully before the host's 180-second hard timeout, so the
    # overlay disappears and foreground restoration still runs.
    def timed_out():
        state['result'] = {'error': '截图已超时，请重试。'}
        close()
    root.after(170000, timed_out)
    root.deiconify()
    root.update_idletasks()
    hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(-1), left, top, width, height, 0x0040)
    root.lift()
    root.focus_force()
    try:
        root.mainloop()
    finally:
        if previous:
            user32.SetForegroundWindow(previous)
    state['result']['targetWindow'] = int(previous or 0)
    return state['result']


if __name__ == '__main__':
    if '--self-test' in sys.argv:
        self_test()
    else:
        try:
            import argparse
            parser = argparse.ArgumentParser()
            parser.add_argument('--output')
            parser.add_argument('--target-window', type=int)
            args = parser.parse_args()
            result = capture(args.output, args.target_window)
        except Exception as exc:
            result = {'error': str(exc)}
        print(json.dumps(result, ensure_ascii=True), flush=True)
