# Starts everything APEX needs when Windows signs in, then keeps it running:
# MetaTrader 5, APEX (apex serve on port 8000) and the ngrok phone link (run-ngrok.ps1).
# Every minute it checks again and starts whatever has stopped. Log: %TEMP%\apex-autostart.log
$app = $PSScriptRoot
$log = "$env:TEMP\apex-autostart.log"
$mt5 = 'C:\Program Files\MetaTrader 5\terminal64.exe'

function Write-Log($msg) { Add-Content $log "$(Get-Date -Format s) $msg" }

function Test-Apex {
    try { (Invoke-WebRequest http://127.0.0.1:8000/api/health -UseBasicParsing -TimeoutSec 20).StatusCode -eq 200 }
    catch { $false }
}

Write-Log "autostart started"
$apexFails = 0
$ngrokStarted = $false
while ($true) {
    if (-not (Get-Process terminal64 -ErrorAction SilentlyContinue) -and (Test-Path $mt5)) {
        Write-Log "starting MetaTrader 5"
        Start-Process $mt5
        Start-Sleep 25  # let it log in before APEX asks it for prices
    }
    if (-not (Get-Process apex -ErrorAction SilentlyContinue)) {
        Write-Log "starting APEX"
        Start-Process "$app\.venv\Scripts\apex.exe" -ArgumentList 'serve' -WorkingDirectory $app -WindowStyle Hidden `
            -RedirectStandardOutput "$env:TEMP\apex-serve.log" -RedirectStandardError "$env:TEMP\apex-serve.err.log"
        $apexFails = 0
        Start-Sleep 30
    } elseif (-not (Test-Apex)) {
        # Running but not answering: give it 5 minutes (a busy start can be slow), then restart it.
        $apexFails++
        if ($apexFails -ge 5) {
            Write-Log "APEX not answering for 5 minutes: restarting it"
            Get-Process apex -ErrorAction SilentlyContinue | Stop-Process -Force
            $apexFails = 0
            continue
        }
    } else {
        $apexFails = 0
    }
    if (-not $ngrokStarted) {
        # run-ngrok.ps1 keeps ngrok up by itself, so it is started once (and not at all if ngrok already runs).
        $ngrokStarted = $true
        if (-not (Get-Process ngrok -ErrorAction SilentlyContinue)) {
            Write-Log "starting the ngrok link"
            Start-Process powershell -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
                '-File', "$app\run-ngrok.ps1" -WorkingDirectory $app
        }
    }
    Start-Sleep 60
}
