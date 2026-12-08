"""One capture transaction, pinned to one window; both UI surfaces use this."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time
import uuid
from runtime import Cancelled,NamedMutex,ProcessOwner,Supervisor,UiaServer,WindowOwner,own_process_tree,u

BASE=Path(__file__).resolve().parent

def transaction(args):
    owner=ProcessOwner(args.owner_pid)
    supervisor=Supervisor(owner)
    # Kernel closes the job on a crash/force termination as well as normal exit.
    own_process_tree()
    def watch_owner():
        while not supervisor.stopping.wait(.3):
            if not owner.alive():os._exit(0)
    threading.Thread(target=watch_owner,daemon=True).start()
    target=None;server=UiaServer(supervisor,BASE/'paste.ps1')
    image=None
    total_deadline=time.monotonic()+190
    try:
        with NamedMutex('CodexScreenshotCapture.v2') as lock:
            if not lock.acquired:return {'ok':False,'busy':True}
            hwnd=args.target or int(u.GetForegroundWindow() or 0)
            target=WindowOwner(hwnd,args.surface)
            if args.snapshot:
                info=json.loads(args.snapshot)
                if not info.get('ok') or info.get('target')!=hwnd or info.get('pid')!=target.pid:
                    raise Cancelled('原窗口实例已经更换')
                # Start the paste worker while the user selects; no cold UIA
                # process or repeated chat traversal delays showing the overlay.
                server.warm()
            else:
                deadline=time.monotonic()+(args.wait if args.wait is not None else 12)
                while True:
                    target.check();supervisor.check()
                    info=server.request({'operation':'probe','target':hwnd,'surface':args.surface},timeout=12)
                    if info.get('ok'):break
                    if time.monotonic()>=deadline:return info
                    if int(u.GetForegroundWindow() or 0)!=hwnd:raise Cancelled('前台窗口已更换')
                    time.sleep(.25)
            if args.probe:return info
            if int(u.GetForegroundWindow() or 0)!=hwnd:raise Cancelled('前台窗口已更换')
            store=Path(args.store);store.mkdir(parents=True,exist_ok=True)
            image=store/f'screenshot-{uuid.uuid4().hex}.png'
            command=[sys.executable,str(BASE/'selector.py'),'--output',str(image),'--target-window',str(hwnd)]
            completed=supervisor.run(command,timeout=min(172,max(1,total_deadline-time.monotonic()-12)),check=target.check)
            if completed.returncode:raise RuntimeError('截图控件异常退出，请重试')
            result=json.loads(completed.stdout.lstrip('\ufeff'))
            if result.get('cancelled'):return {'ok':False,'cancelled':True}
            if result.get('error'):raise RuntimeError(result['error'])
            target.check();supervisor.check()
            if not image.is_file() or image.stat().st_size>64*1024*1024:raise RuntimeError('截图文件无效')
            with image.open('rb') as stream:
                if stream.read(8)!=b'\x89PNG\r\n\x1a\n':raise RuntimeError('截图文件格式无效')
            request={key:info[key] for key in ('target','pid','started','composer')}
            request.update(operation='paste',surface=args.surface,imagePath=str(image))
            pasted=server.request(request,timeout=12)
            if not pasted.get('ok'):return {'ok':False,'error':pasted.get('error','图片未能插入'),'imagePath':str(image)}
            return {'ok':True,'pasted':True,'verified':pasted.get('verified',False),'target':hwnd,'imagePath':str(image)}
    except Cancelled:
        return {'ok':False,'cancelled':True,**({'imagePath':str(image)} if image and image.exists() else {})}
    except Exception as exc:
        return {'ok':False,'error':str(exc),**({'imagePath':str(image)} if image and image.exists() else {})}
    finally:
        supervisor.close();server.close()
        if target:target.close()
        owner.close()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--surface',choices=['desktop','vscode'],required=True)
    parser.add_argument('--owner-pid',type=int,required=True)
    parser.add_argument('--target',type=int,default=0)
    parser.add_argument('--store',default=str(Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'CodexScreenshot'/'captures'))
    parser.add_argument('--probe',action='store_true')
    parser.add_argument('--snapshot')
    parser.add_argument('--wait',type=float,default=None)
    args=parser.parse_args()
    try:result=transaction(args)
    except Exception as exc:result={'ok':False,'error':str(exc)}
    print(json.dumps(result,ensure_ascii=True),flush=True)

if __name__=='__main__':main()
