$ErrorActionPreference = "Stop"
$pidFile = Join-Path ([Environment]::GetFolderPath("ApplicationData")) "KorporClassroom\student-tray.pid"
$stopped = $false

if (Test-Path $pidFile) {
  $procId = Get-Content $pidFile | Select-Object -First 1
  if ($procId) {
    Stop-Process -Id ([int]$procId) -Force -ErrorAction SilentlyContinue
    $stopped = $true
  }
  Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}

$fallback = Get-CimInstance Win32_Process |
  Where-Object {
    $_.Name -in @("python.exe", "pythonw.exe") -and
    $_.CommandLine -like "*student_tray.py*"
  }

foreach ($process in $fallback) {
  Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
  $stopped = $true
}

if ($stopped) {
  Write-Output "Stopped Korpor Native Student Client."
} else {
  Write-Output "Korpor Native Student Client is not running."
}
