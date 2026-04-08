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
$pythonw = Get-PythonwPath
$trayScript = Join-Path $root "tray\\student_tray.py"
$startupDir = [Environment]::GetFolderPath("Startup")
$startupFile = Join-Path $startupDir "KorporStudentTray.cmd"

$content = @"
@echo off
cd /d "$root"
start "" "$pythonw" "$trayScript"
"@

Set-Content -Path $startupFile -Value $content -Encoding Ascii
Write-Output "Installed Korpor Native Student Client to Windows Startup."
