param([switch]$Server,[string]$RequestPath,[switch]$LibraryOnly)
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms,System.Drawing
Add-Type @"
using System;using System.Runtime.InteropServices;
public static class CaptureWindow {
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern uint GetClipboardSequenceNumber();
 [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
 [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h,out Rect r);
 [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr c);
 public struct Rect {public int Left,Top,Right,Bottom;}
 private delegate bool EnumProc(IntPtr h,IntPtr p);
 [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr h,EnumProc callback,IntPtr p);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr h,System.Text.StringBuilder name,int count);
 [DllImport("oleacc.dll")] private static extern int AccessibleObjectFromWindow(IntPtr h,uint id,ref Guid iid,[MarshalAs(UnmanagedType.Interface)] out object result);
 public static void PrimeAccessibility(IntPtr h) {
  EnumChildWindows(h,delegate(IntPtr child,IntPtr unused) {
   var name=new System.Text.StringBuilder(128);GetClassName(child,name,128);
   if(name.ToString()=="Chrome_RenderWidgetHostHWND") {
    var iid=new Guid("618736E0-3C3D-11CF-810C-00AA00389B71");object result=null;
    try {AccessibleObjectFromWindow(child,0xFFFFFFFC,ref iid,out result);}
    finally {if(result!=null && Marshal.IsComObject(result))Marshal.ReleaseComObject(result);}
   }
   return true;
  },IntPtr.Zero);
 }
}
"@
[CaptureWindow]::SetProcessDpiAwarenessContext([IntPtr](-4))|Out-Null
$AE=[Windows.Automation.AutomationElement]
$CT=[Windows.Automation.ControlType]
$TS=[Windows.Automation.TreeScope]
$Walker=[Windows.Automation.TreeWalker]::ControlViewWalker
$script:AnchorCache=$null
function Box($element) {
 $r=$element.Current.BoundingRectangle
 if($r.IsEmpty -or $r.Width -le 0 -or $r.Height -le 0){throw '控件正在切换，位置暂不可用'}
 foreach($value in @($r.Left,$r.Top,$r.Width,$r.Height)) {
  if([double]::IsNaN($value) -or [double]::IsInfinity($value)){throw '控件正在切换，位置暂不可用'}
 }
 return @{left=$r.Left;top=$r.Top;width=$r.Width;height=$r.Height}
}
function InCodexView($editor,$window) {
 $p=$editor
 for($i=0;$i -lt 18 -and $p;$i++) {
  $c=$p.Current
  if($c.ControlType -eq $CT::Document -and $c.Name -match '^(Codex|OpenAI Codex|ChatGPT)$') {return $true}
  if([Windows.Automation.Automation]::Compare($p,$window)){break}
  $p=$Walker.GetParent($p)
 }
 return $false
}
function ComposerScope($composer,$window) {
 $b=$composer.Current.BoundingRectangle;$scope=$composer;$p=$Walker.GetParent($composer)
 for($i=0;$i -lt 12 -and $p;$i++) {
  if([Windows.Automation.Automation]::Compare($p,$window)){break}
  $r=$p.Current.BoundingRectangle
  if($r.Width -gt $b.Width+160 -or $r.Height -gt [Math]::Max(600,$b.Height+400)){break}
  if($r.Height -ge $b.Height+20){$scope=$p}
  $p=$Walker.GetParent($p)
 }
 if([Windows.Automation.Automation]::Compare($scope,$composer)){return $window}
 return $scope
}
function AttachmentCount($window,$surface,$scope) {
 if(!$scope){$scope=$window}
 $condition=[Windows.Automation.PropertyCondition]::new($AE::ControlTypeProperty,$CT::Button)
 $count=0
 foreach($e in $scope.FindAll($TS::Descendants,$condition)) {
  $c=$e.Current
  if(!$c.IsOffscreen -and $c.Name -match '^(Remove|移除|删除).*(image|图像|图片|png|jpe?g|webp|attachment|附件)' -and ($surface -eq 'desktop' -or (InCodexView $e $window))) {$count++}
 }
 return $count
}
function Find-Composers($window,$surface) {
  $editCondition=[Windows.Automation.PropertyCondition]::new($AE::ControlTypeProperty,$CT::Edit)
  $editors=$window.FindAll($TS::Descendants,$editCondition)
  $candidates=@()
  foreach($edit in $editors) {
   $c=$edit.Current
   $rect=$c.BoundingRectangle
   if($c.IsOffscreen -or !$c.IsEnabled -or $rect.IsEmpty -or $rect.Width -lt 80 -or $rect.Height -le 0 -or [double]::IsNaN($rect.Left) -or [double]::IsInfinity($rect.Left)){continue}
   $explicit=$c.Name -match '^(和\s*Codex\s*一起工作|Work with Codex|Ask Codex|Ask Codex anything|向\s*Codex\s*提问|Message Codex)$'
   $primary=$explicit -or $c.ClassName -match '\bProseMirror\b'
   if(($surface -eq 'desktop' -and ($explicit -or ($primary -and (InCodexView $edit $window)))) -or ($surface -eq 'vscode' -and $primary -and (InCodexView $edit $window))) {$candidates+=,$edit}
  }
  return $candidates
}
function Invoke-Request($req) {
 try {
  if($req.surface -notin @('desktop','vscode')){throw '截图入口无效'}
  $h=if($req.target){[IntPtr][long]$req.target}else{[CaptureWindow]::GetForegroundWindow()}
  if(![CaptureWindow]::IsWindow($h)){throw '原窗口已经关闭'}
  [uint32]$targetPid=0
  [CaptureWindow]::GetWindowThreadProcessId($h,[ref]$targetPid)|Out-Null
  $proc=Get-Process -Id $targetPid
  if($req.surface -eq 'vscode') {
   if($proc.ProcessName -notin @('Code','Code - Insiders')){throw '当前不是发起截图的 VS Code 窗口'}
  } else {
   if($proc.ProcessName -notin @('ChatGPT','Codex') -or $proc.Path -notmatch 'OpenAI'){throw '当前不是 Codex 桌面窗口'}
  }
  $start=$proc.StartTime.Ticks.ToString()
  if($req.pid -and ([long]$req.pid -ne $targetPid -or [string]$req.started -ne $start)){throw '原窗口实例已经更换'}
  if($req.operation -eq 'anchor' -and $script:AnchorCache) {
   $cache=$script:AnchorCache
   if($cache.target -eq $h.ToInt64() -and $cache.pid -eq $targetPid -and $cache.started -eq $start) {
    try {
     if($cache.editor.Current.IsOffscreen -or $cache.anchor.Current.IsOffscreen){throw 'Anchor hidden'}
     $wr=New-Object CaptureWindow+Rect
     [CaptureWindow]::GetWindowRect($h,[ref]$wr)|Out-Null
     return @{ok=$true;cached=$true;pid=$targetPid;started=$start;composer=$cache.runtime;target=$h.ToInt64();bounds=(Box $cache.editor);anchor=(Box $cache.anchor);window=@{left=$wr.Left;top=$wr.Top;width=($wr.Right-$wr.Left);height=($wr.Bottom-$wr.Top)}}
    } catch {$script:AnchorCache=$null}
   }
  }
  $window=$AE::FromHandle($h)
  $candidates=@(Find-Composers $window $req.surface)
  if($candidates.Count -eq 0) {
   # Chromium initially exposes only the native frame after app startup.
   # Query its renderer's MSAA provider to initialize that window's UIA tree.
   [CaptureWindow]::PrimeAccessibility($h)
   Start-Sleep -Milliseconds 150
   $window=$AE::FromHandle($h)
   $candidates=@(Find-Composers $window $req.surface)
  }
  if($candidates.Count -ne 1){return @{ok=$false;code=if($candidates.Count -eq 0){"composer_missing"}else{"composer_ambiguous"};error="当前窗口中可用的 Codex 输入框为 $($candidates.Count) 个，请先打开要使用的聊天"}}
  $composer=$candidates[0]
  $runtime=($composer.GetRuntimeId() -join ',')
  if($req.composer -and [string]$req.composer -ne $runtime){throw '截图期间输入框发生变化，已停止自动插入'}
  $wr=New-Object CaptureWindow+Rect
  [CaptureWindow]::GetWindowRect($h,[ref]$wr)|Out-Null
  $result=@{ok=$true;target=$h.ToInt64();pid=$targetPid;started=$start;composer=$runtime;name=$composer.Current.Name;bounds=(Box $composer);window=@{left=$wr.Left;top=$wr.Top;width=($wr.Right-$wr.Left);height=($wr.Bottom-$wr.Top)}}
  $scope=ComposerScope $composer $window
  if($req.operation -in @('probe','anchor')) {
   if($req.surface -eq 'desktop') {
    $labels=@('Full access','完全访问','完整访问','全面访问','完全访问权限','フルアクセス','更改权限','Change permissions','Change approval mode','Permissions','Default permissions','Read-only','默认权限','只读','更改审批模式')
    $conditions=[Windows.Automation.Condition[]]@($labels | ForEach-Object {[Windows.Automation.PropertyCondition]::new($AE::NameProperty,$_ )})
    $condition=[Windows.Automation.OrCondition]::new($conditions)
    $matches=$scope.FindAll($TS::Descendants,$condition)
    foreach($e in $matches) {
     $r=$e.Current.BoundingRectangle;$b=$result.bounds
     if($e.Current.IsOffscreen -or $r.Top -lt $b.top -or $r.Top -gt $b.top+$b.height+150 -or $r.Left -lt $b.left-20 -or $r.Right -gt $b.left+$b.width){continue}
     $anchor=$e;$parent=$Walker.GetParent($e)
     for($i=0;$i -lt 3 -and $parent;$i++) {
      if($parent.Current.ControlType -eq $CT::Button -and $parent.Current.BoundingRectangle.Width -lt 220){$anchor=$parent;break}
      $parent=$Walker.GetParent($parent)
     }
     $result.anchor=Box $anchor
     $script:AnchorCache=@{target=$h.ToInt64();pid=$targetPid;started=$start;editor=$composer;anchor=$anchor;runtime=$runtime}
     break
    }
   }
   return $result
  }
  if($req.operation -ne 'paste'){throw '操作无效'}
  if([CaptureWindow]::GetForegroundWindow() -ne $h){throw '你已切换到其他窗口，截图已保留，可返回原窗口手动粘贴'}
  $composer.SetFocus()
  Start-Sleep -Milliseconds 100
  $focused=$AE::FocusedElement
  if(![Windows.Automation.Automation]::Compare($composer,$focused)){throw 'Codex 输入框未获得焦点，截图已保留'}
  $before=AttachmentCount $window $req.surface $scope
  $image=[Drawing.Image]::FromFile([string]$req.imagePath)
  try {
   $copied=$false
   for($i=0;$i -lt 8;$i++) {
    try {[Windows.Forms.Clipboard]::SetImage($image);$copied=$true;break} catch {Start-Sleep -Milliseconds 60}
   }
   if(!$copied){throw '剪贴板正在被占用，截图已保留'}
   $sequence=[CaptureWindow]::GetClipboardSequenceNumber()
  } finally {$image.Dispose()}
  if([CaptureWindow]::GetForegroundWindow() -ne $h -or ![Windows.Automation.Automation]::Compare($composer,$AE::FocusedElement)){throw '粘贴前焦点发生变化，截图已保留'}
  # Append without replacing a selection in the user's existing draft.
  $pattern=$null;$positioned=$false
  try {
   if($composer.TryGetCurrentPattern([Windows.Automation.TextPattern]::Pattern,[ref]$pattern)) {
    $range=$pattern.DocumentRange.Clone()
    $range.MoveEndpointByRange([Windows.Automation.Text.TextPatternRangeEndpoint]::Start,$range,[Windows.Automation.Text.TextPatternRangeEndpoint]::End)
    $range.Select();$positioned=$true
   }
  } catch {$positioned=$false}
  if(!$positioned) {[Windows.Forms.SendKeys]::SendWait('^{END}')}
  if([CaptureWindow]::GetForegroundWindow() -ne $h -or ![Windows.Automation.Automation]::Compare($composer,$AE::FocusedElement)){throw '粘贴前焦点发生变化，截图已保留'}
  if([CaptureWindow]::GetClipboardSequenceNumber() -ne $sequence){throw '剪贴板内容发生变化，已停止自动粘贴'}
  [Windows.Forms.SendKeys]::SendWait('^v')
  $verified=$false
  for($i=0;$i -lt 20;$i++) {
   Start-Sleep -Milliseconds 100
   if((AttachmentCount $window $req.surface $scope) -gt $before){$verified=$true;break}
  }
  if(!$verified){throw '未能确认图片附件，请检查输入框；截图已保留'}
  $result.pasted=$true
  $result.verified=$true
  return $result
 } catch {return @{ok=$false;error=$_.Exception.Message}}
}
if($LibraryOnly){return}
if($Server) {
 while($null -ne ($line=[Console]::ReadLine())) {
  try {$req=$line|ConvertFrom-Json;$result=Invoke-Request $req} catch {$result=@{ok=$false;error=$_.Exception.Message}}
  [Console]::WriteLine(($result|ConvertTo-Json -Depth 8 -Compress))
 }
} else {
 try {$req=Get-Content -LiteralPath $RequestPath -Raw -Encoding UTF8|ConvertFrom-Json;$result=Invoke-Request $req} catch {$result=@{ok=$false;error=$_.Exception.Message}}
 $result|ConvertTo-Json -Depth 8 -Compress
 if(!$result.ok){exit 1}
}
