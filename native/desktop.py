"""One owned companion, anchored to the desktop composer's Full access control."""
from pathlib import Path
import ctypes
from ctypes import wintypes as w
import json
import logging
import math
from logging.handlers import RotatingFileHandler
import os
import queue
import sys
import threading
import time
import tkinter as tk
from PIL import Image,ImageDraw,ImageTk
from runtime import Cancelled,NamedMutex,Supervisor,UiaServer,WindowOwner,own_process_tree,u,k

BASE=Path(__file__).resolve().parent
log=logging.getLogger('codex-screenshot')
u.GetParent.argtypes=[w.HWND];u.GetParent.restype=w.HWND
u.GetWindowLongW.argtypes=[w.HWND,ctypes.c_int];u.GetWindowLongW.restype=ctypes.c_long
u.SetWindowLongW.argtypes=[w.HWND,ctypes.c_int,ctypes.c_long]
u.SetWindowPos.argtypes=[w.HWND,w.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,w.UINT]
u.ShowWindow.argtypes=[w.HWND,ctypes.c_int]
u.GetDpiForWindow.argtypes=[w.HWND];u.GetDpiForWindow.restype=w.UINT

def valid_rect(rect):
    return (isinstance(rect,dict)
            and all(isinstance(rect.get(k),(int,float)) and math.isfinite(rect[k]) for k in ('left','top','width','height'))
            and rect['width']>0 and rect['height']>0)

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

def foreground_target():
    hwnd=u.GetForegroundWindow()
    try:
        owner=WindowOwner(hwnd,'desktop');owner.close();return int(hwnd)
    except (Cancelled,OSError):return None

def main():
    instance=NamedMutex('CodexScreenshotCompanion')
    if not instance.acquired:instance.close();return
    own_process_tree()
    log.info('Desktop connector started pid=%s',os.getpid())
    try:u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError,OSError):pass
    supervisor=Supervisor();server=UiaServer(supervisor,BASE/'paste.ps1')
    root=tk.Tk();root.title('Codex 截图按钮');root.overrideredirect(True)
    root.attributes('-topmost',True);root.configure(bg='white');root.withdraw()
    state={'target':None,'anchor':None,'visible':False,'busy':False,'hover':False,'size':28,'pending':False,'last_probe':0,'last_seen':time.monotonic(),'ever_seen':False,'closing':False,'last_error':None,'snapshot':None,'faulted':False}
    # At most one probe and one capture can finish concurrently. Window-event
    # floods are coalesced flags, so they cannot drop a completion or grow a queue.
    def report_callback(exc,value,tb):
        log.error('Desktop UI callback failed',exc_info=(exc,value,tb));state['faulted']=True;root.destroy()
    root.report_callback_exception=report_callback
    events=queue.SimpleQueue();refresh_needed=threading.Event();layout_needed=threading.Event()
    probes=queue.Queue(maxsize=1);stopped=threading.Event()
    canvas=tk.Canvas(root,width=28,height=28,highlightthickness=0,bd=0,bg='white',cursor='hand2');canvas.pack()
    image_id=canvas.create_image(0,0,anchor='nw');images={}
    root.update_idletasks();hwnd=u.GetParent(root.winfo_id()) or root.winfo_id()
    u.SetWindowLongW(hwnd,-20,u.GetWindowLongW(hwnd,-20)|0x08000000|0x80)
    def post(kind,data=None):
        if stopped.is_set():return
        if kind=='foreground':refresh_needed.set()
        elif kind=='layout':layout_needed.set()
        else:events.put((kind,data))
    def paint():
        key=(state['size'],state['hover'])
        if key not in images:images[key]=ImageTk.PhotoImage(draw_icon(*key),master=root)
        canvas.itemconfigure(image_id,image=images[key])
    def hide():
        if state['visible']:u.ShowWindow(hwnd,0)
        state['visible']=False
    def position(target):
        anchor=state['anchor'];rect=w.RECT()
        if not anchor or anchor['target']!=target or not u.GetWindowRect(target,ctypes.byref(rect)):return False
        if rect.right-rect.left!=anchor['window_width'] or rect.bottom-rect.top!=anchor['window_height'] or u.IsIconic(target):
            u.ShowWindow(hwnd,0);post('layout');return False
        x=rect.left+anchor['x'];y=rect.top+anchor['y']
        u.SetWindowPos(hwnd,w.HWND(-1),x,y,0,0,0x0011|0x0200|0x4000)
        return True
    def request_probe(target):
        if state['pending'] or state['closing']:return
        state['pending']=True;state['last_probe']=time.monotonic()
        try:probes.put_nowait(target)
        except queue.Full:state['pending']=False
    def probe_worker():
        while not stopped.is_set():
            try:target=probes.get(timeout=.3)
            except queue.Empty:
                # The one resident connector survives app restarts, while idle
                # accessibility workers do not outlive the app/window session.
                if time.monotonic()-state['last_seen']>15:server.close()
                continue
            try:data=server.request({'operation':'anchor','surface':'desktop','target':target},timeout=8)
            except Exception as exc:data={'ok':False,'error':str(exc)}
            post('probe',(target,data))
    threading.Thread(target=probe_worker,daemon=True,name='composer-anchor').start()
    def refresh(force=False):
        if state['closing'] or state['busy']:return
        target=foreground_target()
        if not target:
            hide();return
        state['last_seen']=time.monotonic();state['ever_seen']=True
        if state['target']!=target:
            state['target']=target;state['anchor']=None;hide();force=True
        if force or time.monotonic()-state['last_probe']>(1 if state['anchor'] else 5):request_probe(target)
        if state['anchor'] and position(target):
            if not state['visible']:
                # Tk deiconify can activate its window even with NOACTIVATE.
                # Native show keeps keyboard focus in the original composer.
                u.ShowWindow(hwnd,4);state['visible']=True;position(target)
        else:hide()
    def receive_probe(target,data):
        state['pending']=False
        if target!=state['target'] or state['closing']:return
        if not data.get('ok') or not all(valid_rect(data.get(k)) for k in ('anchor','window','bounds')):
            error=data.get('error','Composer permissions control unavailable')
            if error!=state['last_error']:log.warning('Anchor pending: %s',error);state['last_error']=error
            state['anchor']=None;hide();return
        if not state['anchor']:log.info('Composer anchor attached target=%s',target)
        state['last_error']=None
        if any(key not in data for key in ('ok','target','pid','started','composer')):
            state['anchor']=None;hide();return
        state['snapshot']={key:data[key] for key in ('ok','target','pid','started','composer')}
        a=data['anchor'];rect=data['window'];bounds=data['bounds']
        size=max(24,round(28*(u.GetDpiForWindow(target) or 96)/96))
        x=round(a['left']+a['width']+4);y=round(a['top']+(a['height']-size)/2)
        # Reserve the model/send controls at the other end of the composer.
        if x+size>bounds['left']+bounds['width']-150:
            state['anchor']=None;hide();return
        state['anchor']={'target':target,'x':x-rect['left'],'y':y-rect['top'],'window_width':rect['width'],'window_height':rect['height']}
        if size!=state['size'] or not images:
            state['size']=size;images.clear();canvas.configure(width=size,height=size);root.geometry(f'{size}x{size}');paint()
            gdi=ctypes.windll.gdi32;gdi.CreateRoundRectRgn.restype=w.HANDLE
            u.SetWindowRgn.argtypes=[w.HWND,w.HANDLE,w.BOOL]
            u.SetWindowRgn(hwnd,gdi.CreateRoundRectRgn(0,0,size+1,size+1,size//2,size//2),True)
        refresh()
    def capture_worker(target,snapshot):
        try:
            completed=supervisor.run([sys.executable,str(BASE/'bridge.py'),'--surface','desktop','--owner-pid',str(os.getpid()),'--target',str(target),'--snapshot',snapshot],timeout=195)
            result=json.loads(completed.stdout.lstrip('\ufeff')) if completed.stdout.strip() else {'cancelled':True}
        except Cancelled:return
        except Exception as exc:result={'ok':False,'error':str(exc)}
        post('capture',result)
    def clicked(event=None):
        target=state['target']
        if state['busy'] or not target or foreground_target()!=target:return
        snapshot=json.dumps(state['snapshot'],ensure_ascii=True)
        state['busy']=True;hide()
        root.after(70,lambda:threading.Thread(target=capture_worker,args=(target,snapshot),daemon=True,name='screenshot-transaction').start())
    def finish(data):
        state['busy']=False;refresh(force=True)
        if data.get('error'):
            from tkinter import messagebox
            message=data['error']
            if data.get('imagePath'):message+='\n\n图片保存在：'+data['imagePath']
            messagebox.showerror('截图未能自动插入',message,parent=root)
    def hover(value):state['hover']=value;paint()
    canvas.bind('<Button-1>',clicked);canvas.bind('<Enter>',lambda e:hover(True));canvas.bind('<Leave>',lambda e:hover(False))
    menu=tk.Menu(root,tearoff=False);menu.add_command(label='退出截图按钮',command=root.destroy)
    canvas.bind('<Button-3>',lambda e:menu.tk_popup(e.x_root,e.y_root))
    # Native event thread must never call Tcl/Tk; positions use cached offsets.
    hook_state={'thread':0};hook_ready=threading.Event()
    def watch_events():
        callback_type=ctypes.WINFUNCTYPE(None,w.HANDLE,w.DWORD,w.HWND,w.LONG,w.LONG,w.DWORD,w.DWORD)
        u.SetWinEventHook.argtypes=[w.DWORD,w.DWORD,w.HMODULE,callback_type,w.DWORD,w.DWORD,w.DWORD];u.SetWinEventHook.restype=w.HANDLE
        u.UnhookWinEvent.argtypes=[w.HANDLE]
        u.GetMessageW.argtypes=[ctypes.POINTER(w.MSG),w.HWND,w.UINT,w.UINT]
        u.PostThreadMessageW.argtypes=[w.DWORD,w.UINT,w.WPARAM,w.LPARAM]
        hook_state['thread']=k.GetCurrentThreadId()
        @callback_type
        def callback(h,event,target,obj,child,thread,when):
            if stopped.is_set():return
            if event==0x800B and int(target or 0)==state['target'] and obj==0:
                if state['visible'] and not state['busy']:position(state['target'])
            elif event==3:post('foreground')
        hooks=[u.SetWinEventHook(3,3,None,callback,0,0,2),u.SetWinEventHook(0x800B,0x800B,None,callback,0,0,2)]
        hook_ready.set();msg=w.MSG()
        try:
            while u.GetMessageW(ctypes.byref(msg),None,0,0)>0:
                u.TranslateMessage(ctypes.byref(msg));u.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hook in hooks:
                if hook:u.UnhookWinEvent(hook)
    watcher=threading.Thread(target=watch_events,daemon=True,name='window-events');watcher.start();hook_ready.wait(1)
    def drain():
        for _ in range(2):
            try:kind,data=events.get_nowait()
            except queue.Empty:break
            if kind=='probe':receive_probe(*data)
            elif kind=='capture':finish(data)
            elif kind=='layout':hide();request_probe(state['target'])
            else:refresh()
        if layout_needed.is_set():
            layout_needed.clear();hide()
            if state['target']:request_probe(state['target'])
        if refresh_needed.is_set():refresh_needed.clear();refresh()
        if not state['closing']:root.after(16,drain)
    def recover():
        refresh()
        target=state['target']
        if target:
            try:
                owner=WindowOwner(target,'desktop');owner.close()
            except (Cancelled,OSError):
                hide();state['target']=None;state['anchor']=None
        # Keep one login-session connector to reattach after app restarts.
        # UIA children are closed by the worker after 15 seconds without focus.
        root.after(1000,recover)
    paint();drain();recover()
    try:root.mainloop()
    finally:
        state['closing']=True;stopped.set();supervisor.close();server.close()
        if hook_state['thread']:u.PostThreadMessageW(hook_state['thread'],0x12,0,0)
        watcher.join(timeout=1);instance.close()
    if state['faulted']:raise RuntimeError('Desktop UI loop needs recovery')

if __name__=='__main__':
    folder=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'CodexScreenshot'
    folder.mkdir(parents=True,exist_ok=True)
    handler=RotatingFileHandler(folder/'desktop.log',maxBytes=131072,backupCount=1,encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    log.addHandler(handler);log.setLevel(logging.INFO)
    for attempt in range(3):
        try:main();break
        except Exception:
            log.exception('Desktop connector recovery attempt=%s',attempt+1)
            if attempt==2:raise
            time.sleep(.5*(attempt+1))
