"""Native companion button for the Windows Codex app; no vendor file changes."""
from pathlib import Path
import base64
import ctypes
from ctypes import wintypes
import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import time
from PIL import Image, ImageDraw, ImageTk

BASE = Path(__file__).resolve().parent
STORE = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'CodexScreenshot' / 'captures'
u = ctypes.windll.user32
u.GetForegroundWindow.restype = wintypes.HWND
u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
u.GetParent.argtypes = [wintypes.HWND]
u.GetParent.restype = wintypes.HWND
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
kernel = ctypes.windll.kernel32
kernel.OpenProcess.argtypes = [wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def foreground_target():
    handle = u.GetForegroundWindow()
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    process = kernel.OpenProcess(0x1000, False, pid.value)
    if not process:
        return None
    try:
        text = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(text))
        if not kernel.QueryFullProcessImageNameW(process, 0, text, ctypes.byref(size)):
            return None
        path = text.value.lower()
        if Path(path).name not in ('chatgpt.exe', 'codex.exe') or 'openai' not in path:
            return None
    finally:
        kernel.CloseHandle(process)
    return handle


def draw_icon(size=32, hover=False, success=False):
    """Antialiased version of the DSH four-corner screenshot icon."""
    scale = 4
    im = Image.new('RGB', (size*scale,size*scale), '#f5f5f5' if hover else '#ffffff')
    draw = ImageDraw.Draw(im)
    unit = size*scale/32
    def xy(p): return tuple(round(v*unit) for v in p)
    ink = '#27804a' if success else '#34383e' if hover else '#70747c'
    width = max(1,round(1.6*unit))
    if success:
        draw.line(xy((10,16,14,20,23,11)),fill=ink,width=width,joint='curve')
    else:
        for points in [(8,12,8,9,9,8,12,8),(20,8,23,8,24,9,24,12),(24,20,24,23,23,24,20,24),(12,24,9,24,8,23,8,20)]:
            draw.line(xy(points),fill=ink,width=width,joint='curve')
        draw.ellipse(xy((12,12,20,20)),outline=ink,width=width)
    return im.resize((size,size), Image.Resampling.LANCZOS)


def main():
    kernel.CreateMutexW.restype = wintypes.HANDLE
    mutex = kernel.CreateMutexW(None, False, 'Local\\CodexScreenshotCompanion')
    if kernel.GetLastError() == 183:
        return
    try:
        u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass
    root = tk.Tk()
    root.title('Codex 截图按钮')
    root.overrideredirect(True)
    root.attributes('-topmost', True)
    root.configure(bg='white')
    root.withdraw()
    state = {'busy':False, 'target':None, 'notice':0, 'hover':False, 'success':False, 'visible':False, 'size':32, 'refresh_pending':False}
    canvas = tk.Canvas(root,width=32,height=32,highlightthickness=0,bd=0,bg='white',cursor='hand2')
    canvas.pack()
    image_id = canvas.create_image(0,0,anchor='nw')
    images = {}
    root.update_idletasks()
    widget_hwnd = u.GetParent(root.winfo_id()) or root.winfo_id()
    # The screenshot button never takes focus away from the original composer.
    u.SetWindowLongW(widget_hwnd,-20,u.GetWindowLongW(widget_hwnd,-20)|0x08000000|0x00000080)
    menu = tk.Menu(root,tearoff=False)
    menu.add_command(label='截图并加入输入框', command=lambda: clicked())
    menu.add_separator()
    menu.add_command(label='退出截图按钮',command=root.destroy)
    canvas.bind('<Button-3>',lambda e:menu.tk_popup(e.x_root,e.y_root))

    def paint():
        key = state['size'],state['hover'],state['success']
        if key not in images:
            images[key] = ImageTk.PhotoImage(draw_icon(*key),master=root)
        canvas.itemconfigure(image_id,image=images[key])

    def resize_for(handle):
        try:
            dpi = u.GetDpiForWindow(handle) or 96
        except AttributeError:
            dpi = 96
        size = max(28,round(32*dpi/96))
        if size != state['size'] or not images:
            state['size'] = size
            canvas.configure(width=size,height=size)
            root.geometry(f'{size}x{size}')
            gdi = ctypes.windll.gdi32
            gdi.CreateRoundRectRgn.restype = wintypes.HANDLE
            gdi.CreateRoundRectRgn.argtypes = [ctypes.c_int]*6
            u.SetWindowRgn.argtypes = [wintypes.HWND,wintypes.HANDLE,wintypes.BOOL]
            region = gdi.CreateRoundRectRgn(0,0,size+1,size+1,round(size*.5),round(size*.5))
            u.SetWindowRgn(widget_hwnd,region,True)
            paint()

    def position(handle):
        # Event-driven native movement: no polling interval and no Tk layout
        # round trip while the user is dragging the Codex window.
        rect = wintypes.RECT()
        if not u.GetWindowRect(handle,ctypes.byref(rect)):
            return
        size = state['size']
        dpi_scale = size/32
        x = max(rect.left+8,rect.right-round(100*dpi_scale))
        y = max(rect.top+48,rect.bottom-round(148*dpi_scale))
        u.SetWindowPos(widget_hwnd,wintypes.HWND(-1),x,y,0,0,0x0011|0x0200|0x4000)

    def refresh():
        state['refresh_pending'] = False
        if state['busy']:
            return
        target = foreground_target()
        if target:
            state['target'] = target
            resize_for(target)
            if not state['visible']:
                root.deiconify()
                state['visible'] = True
            position(target)
        elif u.GetForegroundWindow() != widget_hwnd:
            root.withdraw()
            state['visible'] = False

    def schedule_refresh():
        if not state['refresh_pending']:
            state['refresh_pending'] = True
            root.after_idle(refresh)

    def finish(success=False):
        state['busy'] = False
        state['success'] = success
        paint()
        refresh()
        if success:
            root.after(1600,lambda:(state.update(success=False),paint()))

    def show_failure(message):
        from tkinter import messagebox
        finish()
        messagebox.showinfo('截图已保留',message,parent=root)

    def capture(handle):
        try:
            completed = subprocess.run([sys.executable,str(BASE/'selector.py')],capture_output=True,text=True,encoding='utf-8',timeout=180,creationflags=subprocess.CREATE_NO_WINDOW)
            result = json.loads(completed.stdout)
            if result.get('cancelled'):
                root.after(0,finish)
                return
            if result.get('error'):
                raise RuntimeError(result['error'])
            STORE.mkdir(parents=True,exist_ok=True)
            image = STORE/f'screenshot-{time.time_ns()}.png'
            image.write_bytes(base64.b64decode(result['dataUrl'].split(',',1)[1],validate=True))
            completed = subprocess.run(['powershell.exe','-NoProfile','-STA','-ExecutionPolicy','Bypass','-File',str(BASE/'paste.ps1'),'-TargetWindow',str(handle),'-ImagePath',str(image)],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
            info = json.loads(completed.stdout.lstrip('\ufeff'))
            if info.get('ok'):
                root.after(0,finish,True)
            else:
                root.after(0,show_failure,f"{info.get('error','无法插入')}\n\n图片保存在：{image}")
        except Exception as exc:
            message = str(exc)
            def report(text=message):
                from tkinter import messagebox
                finish()
                messagebox.showerror('截图失败',text,parent=root)
            root.after(0,report)

    def clicked(event=None):
        target = state['target']
        if state['busy'] or not target:
            return
        state['busy'] = True
        state['visible'] = False
        root.withdraw()
        root.after(90,lambda:threading.Thread(target=capture,args=(target,),daemon=True).start())

    def hover(value):
        state['hover'] = value
        paint()
    canvas.bind('<Button-1>',clicked)
    canvas.bind('<Enter>',lambda e:hover(True))
    canvas.bind('<Leave>',lambda e:hover(False))

    # WinEvent uses its own Windows message thread. Never call Tk from a
    # ctypes callback: nested Tcl/native callbacks can corrupt Python's GIL
    # state. Movement uses SetWindowPos directly; visibility crosses a queue.
    events = queue.SimpleQueue()
    hook_ready = threading.Event()
    hook_state = {'thread_id': 0, 'installed': False}
    hook_proc = ctypes.WINFUNCTYPE(None,wintypes.HANDLE,wintypes.DWORD,wintypes.HWND,wintypes.LONG,wintypes.LONG,wintypes.DWORD,wintypes.DWORD)
    u.SetWinEventHook.argtypes = [wintypes.DWORD,wintypes.DWORD,wintypes.HMODULE,hook_proc,wintypes.DWORD,wintypes.DWORD,wintypes.DWORD]
    u.SetWinEventHook.restype = wintypes.HANDLE
    u.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    u.PostThreadMessageW.argtypes = [wintypes.DWORD,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG),wintypes.HWND,wintypes.UINT,wintypes.UINT]
    def watch_events():
        hook_state['thread_id'] = kernel.GetCurrentThreadId()
        @hook_proc
        def on_event(hook,event,handle,object_id,child_id,thread_id,event_time):
            if event == 0x800B:
                if handle == state['target'] and object_id == 0 and state['visible'] and not state['busy']:
                    position(handle)
            elif not state['busy']:
                events.put('foreground')
        hooks = [u.SetWinEventHook(3,3,None,on_event,0,0,2),u.SetWinEventHook(0x800B,0x800B,None,on_event,0,0,2)]
        hook_state['installed'] = all(hooks)
        hook_ready.set()
        msg = wintypes.MSG()
        try:
            while u.GetMessageW(ctypes.byref(msg),None,0,0) > 0:
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hook in hooks:
                if hook:u.UnhookWinEvent(hook)
    watcher = threading.Thread(target=watch_events,daemon=True)
    watcher.start()
    hook_ready.wait(1)
    def drain_events():
        needs_refresh = False
        while not events.empty():
            events.get()
            needs_refresh = True
        if needs_refresh:refresh()
        root.after(16,drain_events)
    drain_events()
    def fallback():
        # Recovery only; movement is always handled by WinEvent above.
        refresh()
        root.after(1500,fallback)
    paint()
    fallback()
    try:
        root.mainloop()
    finally:
        if hook_state['thread_id']:u.PostThreadMessageW(hook_state['thread_id'],0x0012,0,0)
        watcher.join(timeout=1)
        kernel.CloseHandle(mutex)


if __name__ == '__main__':
    main()
