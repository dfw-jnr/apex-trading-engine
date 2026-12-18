# Keeps the phone link up: starts ngrok and starts it again whenever it stops.
# Only the Google accounts in APEX_NGROK_EMAILS (comma-separated, in .env or the environment) may sign in.
# With no emails it refuses to start: the link must never be open to any Google account.
$ng = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Ngrok.Ngrok_Microsoft.Winget.Source_8wekyb3d8bbwe\ngrok.exe"
$emails = $env:APEX_NGROK_EMAILS
$envFile = Join-Path $PSScriptRoot '.env'
if (-not $emails -and (Test-Path $envFile)) {
    $line = Get-Content $envFile | Where-Object { $_ -match '^\s*APEX_NGROK_EMAILS\s*=' } | Select-Object -First 1
    if ($line) { $emails = (($line -split '=', 2)[1] -split ' #', 2)[0].Trim() }
}
$allow = @(($emails -split ',') | Where-Object { $_.Trim() } | ForEach-Object { "--oauth-allow-email=$($_.Trim())" })
if (-not $allow.Count) {
    Add-Content "$env:TEMP\ngrok-apex.log" "$(Get-Date -Format s) not starting: APEX_NGROK_EMAILS is empty (set it in .env)"
    Write-Error "APEX_NGROK_EMAILS is empty: set the Google emails allowed to sign in, in .env"
    exit 1
}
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
