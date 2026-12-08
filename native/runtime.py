"""Windows ownership, capture serialization, and bounded child-process supervision."""
from __future__ import annotations
import ctypes
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

u = ctypes.WinDLL('user32', use_last_error=True)
k = ctypes.WinDLL('kernel32', use_last_error=True)
for name, args, result in [
    ('OpenProcess', [w.DWORD,w.BOOL,w.DWORD], w.HANDLE),
    ('CloseHandle', [w.HANDLE], w.BOOL),
    ('WaitForSingleObject', [w.HANDLE,w.DWORD], w.DWORD),
    ('CreateMutexW', [w.LPVOID,w.BOOL,w.LPCWSTR], w.HANDLE),
    ('ReleaseMutex', [w.HANDLE], w.BOOL),
    ('CreateJobObjectW', [w.LPVOID,w.LPCWSTR], w.HANDLE),
    ('SetInformationJobObject', [w.HANDLE,ctypes.c_int,w.LPVOID,w.DWORD], w.BOOL),
    ('AssignProcessToJobObject', [w.HANDLE,w.HANDLE], w.BOOL),
    ('GetCurrentProcess', [], w.HANDLE),
    ('QueryFullProcessImageNameW', [w.HANDLE,w.DWORD,w.LPWSTR,ctypes.POINTER(w.DWORD)], w.BOOL),
]:
    f=getattr(k,name); f.argtypes=args; f.restype=result
for name,args,result in [
    ('GetForegroundWindow',[],w.HWND),('IsWindow',[w.HWND],w.BOOL),
    ('IsWindowVisible',[w.HWND],w.BOOL),('IsIconic',[w.HWND],w.BOOL),
    ('GetWindowThreadProcessId',[w.HWND,ctypes.POINTER(w.DWORD)],w.DWORD),
    ('GetWindowRect',[w.HWND,ctypes.POINTER(w.RECT)],w.BOOL),
]:
    f=getattr(u,name);f.argtypes=args;f.restype=result

class Cancelled(Exception):
    pass

class ProcessOwner:
    """A process handle pins the process instance, even if its PID is reused."""
    def __init__(self,pid):
        self.handle=k.OpenProcess(0x100000|0x1000,False,int(pid))
        if not self.handle: raise Cancelled('所属程序已经退出')
    def alive(self):
        return bool(self.handle) and k.WaitForSingleObject(self.handle,0)==258
    def close(self):
        if self.handle:k.CloseHandle(self.handle);self.handle=None

class WindowOwner(ProcessOwner):
    def __init__(self,hwnd,surface):
        self.hwnd=int(hwnd or 0); self.surface=surface
        pid=w.DWORD();u.GetWindowThreadProcessId(self.hwnd,ctypes.byref(pid))
        if not pid.value:raise Cancelled('原窗口已经关闭')
        self.pid=pid.value
        super().__init__(self.pid)
        text=ctypes.create_unicode_buffer(32768);length=w.DWORD(len(text))
        if not k.QueryFullProcessImageNameW(self.handle,0,text,ctypes.byref(length)):
            self.close();raise Cancelled('无法校验原窗口')
        name=Path(text.value).name.lower()
        allowed = name in ('code.exe','code - insiders.exe') if surface=='vscode' else name in ('chatgpt.exe','codex.exe') and 'openai' in text.value.lower()
        if not allowed:
            self.close();raise Cancelled('目标窗口与截图入口不一致')
    def alive(self):
        pid=w.DWORD();u.GetWindowThreadProcessId(self.hwnd,ctypes.byref(pid))
        return super().alive() and bool(u.IsWindow(self.hwnd)) and pid.value==self.pid
    def check(self):
        if not self.alive():raise Cancelled('原窗口已经关闭，已取消截图')

class _BasicLimits(ctypes.Structure):
    _fields_=[('PerProcessUserTimeLimit',ctypes.c_longlong),('PerJobUserTimeLimit',ctypes.c_longlong),('LimitFlags',w.DWORD),('MinimumWorkingSetSize',ctypes.c_size_t),('MaximumWorkingSetSize',ctypes.c_size_t),('ActiveProcessLimit',w.DWORD),('Affinity',ctypes.c_size_t),('PriorityClass',w.DWORD),('SchedulingClass',w.DWORD)]
class _IoCounters(ctypes.Structure):
    _fields_=[(n,ctypes.c_ulonglong) for n in ('ReadOperationCount','WriteOperationCount','OtherOperationCount','ReadTransferCount','WriteTransferCount','OtherTransferCount')]
class _ExtendedLimits(ctypes.Structure):
    _fields_=[('BasicLimitInformation',_BasicLimits),('IoInfo',_IoCounters),('ProcessMemoryLimit',ctypes.c_size_t),('JobMemoryLimit',ctypes.c_size_t),('PeakProcessMemoryUsed',ctypes.c_size_t),('PeakJobMemoryUsed',ctypes.c_size_t)]

_job_handles=[]
def own_process_tree():
    """Assign self before spawning children; inherited job kills the entire tree.

    Deliberately keep the non-inheritable job handle until process termination.
    A crash, taskkill, extension reload, or normal exit closes it in the kernel.
    """
    job=k.CreateJobObjectW(None,None)
    if not job:raise ctypes.WinError(ctypes.get_last_error())
    info=_ExtendedLimits();info.BasicLimitInformation.LimitFlags=0x2000
    if not k.SetInformationJobObject(job,9,ctypes.byref(info),ctypes.sizeof(info)) or not k.AssignProcessToJobObject(job,k.GetCurrentProcess()):
        error=ctypes.get_last_error();k.CloseHandle(job);raise ctypes.WinError(error)
    _job_handles.append(job)

class NamedMutex:
    def __init__(self,name):
        self.handle=k.CreateMutexW(None,False,'Local\\'+name)
        if not self.handle:raise ctypes.WinError(ctypes.get_last_error())
        self.acquired=k.WaitForSingleObject(self.handle,0) in (0,128)
    def close(self):
        if self.handle:
            if self.acquired:k.ReleaseMutex(self.handle)
            k.CloseHandle(self.handle);self.handle=None
    def __enter__(self):return self
    def __exit__(self,*args):self.close()

class Supervisor:
    def __init__(self,owner=None):
        self.owner=owner;self.stopping=threading.Event();self.children=set();self.lock=threading.Lock()
    def check(self):
        if self.stopping.is_set() or self.owner and not self.owner.alive():raise Cancelled('所属程序已经退出')
    def start(self,args,**kwargs):
        self.check()
        with self.lock:
            self.check()
            p=subprocess.Popen(args,creationflags=subprocess.CREATE_NO_WINDOW,**kwargs)
            self.children.add(p);return p
    def forget(self,p):
        with self.lock:self.children.discard(p)
    def run(self,args,timeout=15,input=None,check=None):
        p=self.start(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace')
        deadline=time.monotonic()+timeout; first=True
        try:
            while True:
                self.check()
                if check:check()
                if time.monotonic()>=deadline:raise TimeoutError('截图操作超时，子进程已回收')
                try:
                    out,err=p.communicate(input=input if first else None,timeout=min(.25,max(.01,deadline-time.monotonic())))
                    return subprocess.CompletedProcess(args,p.returncode,out,err)
                except subprocess.TimeoutExpired:first=False
        finally:
            if p.poll() is None:p.kill()
            p.communicate(timeout=5)
            self.forget(p)
    def close(self):
        self.stopping.set()
        with self.lock:children=list(self.children)
        for p in children:
            if p.poll() is None:
                try:p.kill()
                except OSError:pass
        for p in children:
            try:p.wait(timeout=5)
            except (OSError,subprocess.TimeoutExpired):pass

class UiaServer:
    """One bounded, restartable UIA worker. No thread or process per tick."""
    def __init__(self,supervisor,script):
        self.supervisor=supervisor;self.script=str(script);self.process=None;self.lines=None;self.reader=None;self.lock=threading.Lock()
    def _stop(self):
        p=self.process;self.process=None
        if p:
            if p.poll() is None:p.kill()
            try:p.wait(timeout=3)
            except (OSError,subprocess.TimeoutExpired):pass
            if self.reader:self.reader.join(timeout=1)
            for stream in (p.stdin,p.stdout):
                if stream:
                    try:stream.close()
                    except OSError:pass
            self.supervisor.forget(p)
    def _start(self):
        self._stop();self.lines=queue.Queue(maxsize=2)
        self.process=self.supervisor.start(['powershell.exe','-NoProfile','-STA','-ExecutionPolicy','Bypass','-File',self.script,'-Server'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',errors='replace',bufsize=1)
        stream=self.process.stdout;lines=self.lines
        def read():
            try:
                for line in stream:
                    try:lines.put_nowait(line)
                    except queue.Full:break
            except (OSError,ValueError):pass
            try:lines.put_nowait(None)
            except queue.Full:pass
        self.reader=threading.Thread(target=read,daemon=True);self.reader.start()
    def warm(self):
        with self.lock:
            self.supervisor.check()
            if not self.process or self.process.poll() is not None:self._start()

    def request(self,data,timeout=8):
        with self.lock:
            self.supervisor.check()
            if not self.process or self.process.poll() is not None:self._start()
            try:
                self.process.stdin.write(json.dumps(data,ensure_ascii=True)+'\n');self.process.stdin.flush()
                line=self.lines.get(timeout=timeout)
                if line is None:raise RuntimeError('输入框定位服务已退出')
                return json.loads(line.lstrip('\ufeff'))
            except Exception:
                self._stop();raise
    def close(self):
        with self.lock:self._stop()
