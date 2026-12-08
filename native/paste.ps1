param([long]$TargetWindow, [string]$ImagePath, [switch]$Probe)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms, System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class CaptureWindow {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
}
"@
try {
  $target = [IntPtr]$TargetWindow
  [uint32]$targetPid = 0
  [CaptureWindow]::GetWindowThreadProcessId($target, [ref]$targetPid) | Out-Null
  $targetProcess = Get-Process -Id $targetPid
  if ($targetProcess.ProcessName -notin @('ChatGPT','Codex','Code','Code - Insiders')) { throw '目标窗口不是 Codex 或 VS Code' }
  if (-not $Probe) {
  $image = [System.Drawing.Image]::FromFile($ImagePath)
  try { [System.Windows.Forms.Clipboard]::SetImage($image) } finally { $image.Dispose() }
  }
  $windowElement = [System.Windows.Automation.AutomationElement]::FromHandle($target)
  $condition = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
  $editors = $windowElement.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
  $candidates = @()
  foreach ($edit in $editors) {
    $name = $edit.Current.Name
    if ($name -match '^(和\s*Codex\s*一起工作|Work with Codex|Ask Codex|Ask Codex anything|向\s*Codex\s*提问|Message Codex)$' -and -not $edit.Current.IsOffscreen -and $edit.Current.IsEnabled) { $candidates += $edit }
  }
  if ($candidates.Count -ne 1) { throw "未唯一识别 Codex 输入框（找到 $($candidates.Count) 个），已保留截图，请手动粘贴。" }
  $composer = $candidates[0]
  $bounds = $composer.Current.BoundingRectangle
  if ($Probe) {
    @{ok=$true; name=$composer.Current.Name; left=$bounds.Left; top=$bounds.Top; width=$bounds.Width; height=$bounds.Height} | ConvertTo-Json -Compress
    exit 0
  }
  [CaptureWindow]::SetForegroundWindow($target) | Out-Null
  $composer.SetFocus()
  Start-Sleep -Milliseconds 120
  $focused = [System.Windows.Automation.AutomationElement]::FocusedElement
  if (-not [System.Windows.Automation.Automation]::Compare($composer,$focused)) { throw '输入框没有获得焦点，已保留截图，请手动粘贴。' }
  if ([CaptureWindow]::GetForegroundWindow() -ne $target) { throw '前台窗口发生变化，已保留截图，请手动粘贴。' }
  [System.Windows.Forms.SendKeys]::SendWait('^v')
  @{ok=$true; pasted=$true} | ConvertTo-Json -Compress
} catch {
  @{ok=$false; error=$_.Exception.Message} | ConvertTo-Json -Compress
  exit 1
}
