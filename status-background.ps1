$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$runDir = Join-Path $root ".codex-run"
$pidFile = Join-Path $runDir "background-server.pid"

if (-not (Test-Path $pidFile)) {
  Write-Output "Korpor Classroom is not running in background."
  exit 0
}

$procId = Get-Content $pidFile | Select-Object -First 1
$proc = if ($procId) { Get-Process -Id ([int]$procId) -ErrorAction SilentlyContinue } else { $null }

if (-not $proc) {
  Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
  Write-Output "Korpor Classroom is not running in background."
  exit 0
}

Write-Output "Korpor Classroom background process is running (PID $procId)."
