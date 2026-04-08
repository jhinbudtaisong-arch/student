param(
  [switch]$Background,
  [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$runDir = Join-Path $root ".codex-run"
$pidFile = Join-Path $runDir "background-server.pid"
$stdout = Join-Path $runDir "background-server.out.log"
$stderr = Join-Path $runDir "background-server.err.log"

if (-not (Test-Path $runDir)) {
  New-Item -ItemType Directory -Path $runDir | Out-Null
}

if (-not $Background) {
  python -m uvicorn app.main:app --host 0.0.0.0 --port $Port --reload
  exit $LASTEXITCODE
}

if (Test-Path $pidFile) {
  $existingId = Get-Content $pidFile | Select-Object -First 1
  if ($existingId) {
    $existingProcess = Get-Process -Id ([int]$existingId) -ErrorAction SilentlyContinue
    if ($existingProcess) {
      Write-Output "Korpor Classroom is already running in background on port $Port (PID $existingId)"
      exit 0
    }
  }
  Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}

$proc = Start-Process python -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "$Port") `
  -WorkingDirectory $root `
  -PassThru `
  -RedirectStandardOutput $stdout `
  -RedirectStandardError $stderr

Set-Content -Path $pidFile -Value $proc.Id
Write-Output "Korpor Classroom started in background at http://localhost:$Port (PID $($proc.Id))"
