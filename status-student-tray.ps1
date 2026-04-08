$ErrorActionPreference = "Stop"
$pidFile = Join-Path ([Environment]::GetFolderPath("ApplicationData")) "KorporClassroom\student-tray.pid"

$process = $null
if (Test-Path $pidFile) {
  $procId = Get-Content $pidFile | Select-Object -First 1
  if ($procId) {
    $process = Get-Process -Id ([int]$procId) -ErrorAction SilentlyContinue
  }
}

if (-not $process) {
  $process = Get-CimInstance Win32_Process |
    Where-Object {
      $_.Name -in @("python.exe", "pythonw.exe") -and
      $_.CommandLine -like "*student_tray.py*"
    } |
    Select-Object -First 1
}

if ($process) {
  $procId = if ($process.Id) { $process.Id } else { $process.ProcessId }
  Write-Output "Korpor Native Student Client is running (PID $procId)."
} else {
  Write-Output "Korpor Native Student Client is not running."
}
