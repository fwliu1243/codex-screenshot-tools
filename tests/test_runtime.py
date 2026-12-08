"""Real Windows process-failure tests, without capturing or sending user data."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'native'))
from runtime import Cancelled,NamedMutex,ProcessOwner,Supervisor,UiaServer
ENV={**os.environ,'PYTHONPATH':str(ROOT/'native'),'PYTHONIOENCODING':'utf-8'}

def spawn(code,*args):
    return subprocess.Popen([sys.executable,'-u','-c',code,*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',env=ENV,creationflags=subprocess.CREATE_NO_WINDOW)

def dead(owner,timeout=4):
    deadline=time.monotonic()+timeout
    while owner.alive() and time.monotonic()<deadline:time.sleep(.025)
    return not owner.alive()

class RuntimeTests(unittest.TestCase):
    def test_powershell_script_all_literal_dotnet_types_resolve(self):
        # Exercise the installed Windows PowerShell/.NET, not a source mock.
        script=str(ROOT/'native'/'paste.ps1').replace("'","''")
        command=". '"+script+"' -Server; $tokens=$null;$errors=$null;$ast=[System.Management.Automation.Language.Parser]::ParseFile('"+script+"',[ref]$tokens,[ref]$errors);if($errors.Count){throw $errors[0]};$types=$ast.FindAll({param($n) $n -is [System.Management.Automation.Language.TypeExpressionAst]},$true);foreach($t in $types){$resolved=[type]$t.TypeName.FullName};'types-ok'"
        result=subprocess.run(['powershell.exe','-NoProfile','-STA','-ExecutionPolicy','Bypass','-Command',command],stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding='utf-8',timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('types-ok',result.stdout)
    def test_kernel_reaps_grandchildren_on_force_kill(self):
        code="""from runtime import own_process_tree
import subprocess,sys,json,time
own_process_tree()
c=subprocess.Popen([sys.executable,'-u','-c','import subprocess,sys,time;g=subprocess.Popen([sys.executable,"-c","import time;time.sleep(30)"]);print(g.pid,flush=True);time.sleep(30)'],stdout=subprocess.PIPE,text=True)
print(json.dumps([c.pid,int(c.stdout.readline())]),flush=True)
time.sleep(30)
"""
        p=spawn(code);owners=[]
        try:
            ids=json.loads(p.stdout.readline());owners=[ProcessOwner(pid) for pid in ids]
            p.kill();p.communicate(timeout=5)
            self.assertTrue(all(dead(owner) for owner in owners))
        finally:
            if p.poll() is None:p.kill();p.communicate(timeout=5)
            for owner in owners:owner.close()
    def test_mutex_serializes_processes_and_recovers_abandonment(self):
        name='CodexScreenshot.test.'+str(os.getpid())
        p=spawn("from runtime import NamedMutex;import sys,time;m=NamedMutex(sys.argv[1]);print(m.acquired,flush=True);time.sleep(30)",name)
        try:
            self.assertEqual(p.stdout.readline().strip(),'True')
            with NamedMutex(name) as m:self.assertFalse(m.acquired)
            p.kill();p.communicate(timeout=5)
            with NamedMutex(name) as m:self.assertTrue(m.acquired)
        finally:
            if p.poll() is None:p.kill();p.communicate(timeout=5)
    def test_timeout_reaps_child_and_releases_tracking(self):
        s=Supervisor()
        try:
            with self.assertRaises(TimeoutError):s.run([sys.executable,'-c','import time;time.sleep(30)'],timeout=.15)
            self.assertFalse(s.children)
        finally:s.close()
    def test_disposal_interrupts_wait(self):
        s=Supervisor();timer=threading.Timer(.15,s.close);timer.start()
        try:
            result=s.run([sys.executable,'-c','import time;time.sleep(30)'],timeout=5)
            self.assertNotEqual(result.returncode,0)
        except Cancelled:pass
        finally:timer.join();s.close()
        self.assertFalse(s.children)
    def test_owner_handle_observes_exit(self):
        p=spawn('import time;print("ready",flush=True);time.sleep(30)');owner=ProcessOwner(p.pid)
        try:
            self.assertEqual(p.stdout.readline().strip(),'ready');self.assertTrue(owner.alive())
            p.kill();p.communicate(timeout=5);self.assertTrue(dead(owner))
            s=Supervisor(owner)
            with self.assertRaises(Cancelled):s.start([sys.executable,'-c','pass'])
            self.assertFalse(s.children)
        finally:
            owner.close()
            if p.poll() is None:p.kill();p.communicate(timeout=5)
    def test_empty_or_nonfinite_anchor_is_rejected(self):
        from desktop import valid_rect
        self.assertTrue(valid_rect(dict(left=-1920,top=-100,width=75,height=28)))
        for rect in (None,{},dict(left=float('nan'),top=0,width=75,height=28),dict(left=0,top=float('inf'),width=75,height=28),dict(left=0,top=0,width=0,height=28)):
            self.assertFalse(valid_rect(rect))
        script=str(ROOT/'native'/'paste.ps1').replace("'", "''")
        code=". '"+script+"' -LibraryOnly; $e=[pscustomobject]@{Current=[pscustomobject]@{BoundingRectangle=[System.Windows.Rect]::Empty}};try {Box $e;exit 7}catch{exit 0}"
        result=subprocess.run(['powershell.exe','-NoProfile','-STA','-Command',code],capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_uia_worker_reused_timeout_killed_then_restarted(self):
        with tempfile.TemporaryDirectory(prefix='codex-screenshot-test-') as td:
            script=Path(td)/'server.ps1'
            script.write_text("param([switch]$Server)\nwhile($null -ne ($l=[Console]::ReadLine())) {$v=$l|ConvertFrom-Json;if($v.delay){Start-Sleep -Seconds 30};[Console]::WriteLine('{\"ok\":true}')}\n",encoding='utf-8-sig')
            s=Supervisor();server=UiaServer(s,script)
            try:
                server.warm();warm_pid=server.process.pid
                self.assertTrue(server.request({})['ok']);pid=server.process.pid;owner=ProcessOwner(pid)
                self.assertEqual(warm_pid,pid)
                self.assertTrue(server.request({})['ok']);self.assertEqual(pid,server.process.pid)
                with self.assertRaises(Exception):server.request({'delay':True},timeout=.15)
                self.assertTrue(dead(owner));owner.close()
                self.assertTrue(server.request({})['ok']);self.assertNotEqual(pid,server.process.pid)
            finally:server.close();s.close()
            self.assertFalse(s.children)

if __name__=='__main__':unittest.main(verbosity=2)
