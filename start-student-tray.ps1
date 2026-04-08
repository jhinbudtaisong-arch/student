function Get-PythonwPath {
  $pythonw = Get-Command pythonw.exe -ErrorAction SilentlyContinue
  if ($pythonw) {
    return $pythonw.Source
  }

  $python = Get-Command python.exe -ErrorAction Stop
  $candidate = Join-Path (Split-Path $python.Source) "pythonw.exe"
  if (Test-Path $candidate) {
    return $candidate
  }

  throw "pythonw.exe was not found. Please install Python for Windows first."
}

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$trayScript = Join-Path $root "tray\\student_tray.py"

$existing = Get-CimInstance Win32_Process |
  Where-Object {
    $_.Name -in @("python.exe", "pythonw.exe") -and
    $_.CommandLine -like "*student_tray.py*"
  } |
  Select-Object -First 1

if ($existing) {
  Write-Output "Korpor Native Student Client is already running (PID $($existing.ProcessId))."
  exit 0
}

$pythonw = Get-PythonwPath
$proc = Start-Process -FilePath $pythonw -ArgumentList @($trayScript) -WorkingDirectory $root -PassThru
Write-Output "Started Korpor Native Student Client (PID $($proc.Id))."
