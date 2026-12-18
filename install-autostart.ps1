# Puts a shortcut to autostart.ps1 in this user's Startup folder, so APEX starts at every Windows sign-in.
# To undo: delete "APEX autostart.lnk" from shell:startup.
$app = $PSScriptRoot
$startup = [Environment]::GetFolderPath('Startup')
$lnk = Join-Path $startup 'APEX autostart.lnk'
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
$s.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$app\autostart.ps1`""
$s.WorkingDirectory = $app
$s.WindowStyle = 7
$s.Save()
Write-Output "Shortcut saved: $lnk"
Get-Item $lnk | Select-Object FullName, Length
