# Keeps the phone link up: starts ngrok and starts it again whenever it stops.
# Set APEX_NGROK_EMAILS (comma-separated Google emails allowed to sign in) before running.
$ng = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Ngrok.Ngrok_Microsoft.Winget.Source_8wekyb3d8bbwe\ngrok.exe"
$allow = @(($env:APEX_NGROK_EMAILS -split ',') | Where-Object { $_.Trim() } | ForEach-Object { "--oauth-allow-email=$($_.Trim())" })
while ($true) {
    if (Test-Path $ng) {
        & $ng http 8000 --oauth=google @allow --log=stdout *>> "$env:TEMP\ngrok-apex.log"
        Add-Content "$env:TEMP\ngrok-apex.log" "ngrok stopped at $(Get-Date -Format s), starting again in 10 s"
    } else {
        Add-Content "$env:TEMP\ngrok-apex.log" "ngrok.exe is missing at $(Get-Date -Format s) (removed by antivirus?)"
        Start-Sleep 50
    }
    Start-Sleep 10
}
