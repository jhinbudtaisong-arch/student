$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path (Join-Path $root ".codex-run") "background-server.pid"

if (-not (Test-Path $pidFile)) {
  Write-Output "No background Korpor Classroom process was found."
  exit 0
}

$procId = Get-Content $pidFile | Select-Object -First 1
if ($procId) {
  Stop-Process -Id ([int]$procId) -Force -ErrorAction SilentlyContinue
}

Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
Write-Output "Stopped background Korpor Classroom process."
