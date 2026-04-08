$ErrorActionPreference = "Stop"
$startupFile = Join-Path ([Environment]::GetFolderPath("Startup")) "KorporStudentTray.cmd"

if (Test-Path $startupFile) {
  Remove-Item $startupFile -Force
  Write-Output "Removed Korpor Native Student Client from Windows Startup."
} else {
  Write-Output "Korpor Native Student Client startup entry was not installed."
}
