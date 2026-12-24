$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot

$launchers = Get-Process -Name 'StellarConvoyage' -ErrorAction SilentlyContinue
if ($launchers) {
    foreach ($process in $launchers) {
        Write-Host "Stopping launcher PID $($process.Id)..." -ForegroundColor Cyan
        Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 600
}

$orphans = Get-CimInstance Win32_Process -Filter "Name='python3.11.exe' OR Name='python.exe' OR Name='pythonw3.11.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match 'backend[\\/]run\.py' }
foreach ($process in $orphans) {
    Write-Host "Stopping orphan server PID $($process.ProcessId)..." -ForegroundColor DarkYellow
    Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
}

Write-Host 'StellarConvoyage stopped.' -ForegroundColor Green
