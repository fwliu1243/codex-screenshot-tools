param([switch]$Uninstall)
$ErrorActionPreference='Stop'
$startup=[Environment]::GetFolderPath('Startup')
$link=Join-Path $startup 'Codex Screenshot.lnk'
if($Uninstall) {
 if(Test-Path -LiteralPath $link){Remove-Item -LiteralPath $link}
 Write-Host '已取消桌面截图控件的自动启动。右键截图按钮可退出当前实例。'
 return
}
$launcher=Join-Path $PSScriptRoot '启动Codex截图.vbs'
if(!(Test-Path -LiteralPath $launcher)){throw '截图启动器缺失'}
$shell=New-Object -ComObject WScript.Shell
$shortcut=$shell.CreateShortcut($link)
$shortcut.TargetPath=Join-Path $env:WINDIR 'System32\wscript.exe'
$shortcut.Arguments='"'+$launcher+'"'
$shortcut.WorkingDirectory=$PSScriptRoot
$shortcut.Description='Codex 桌面截图入口；单实例，自动连接当前 Codex 窗口'
$shortcut.Save()
Start-Process -FilePath $shortcut.TargetPath -ArgumentList @('//B',('"'+$launcher+'"')) -WindowStyle Hidden
Write-Host '桌面截图控件已启动，并已设置登录时自动启动。'
