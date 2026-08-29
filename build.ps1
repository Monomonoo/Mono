$ErrorActionPreference = 'Stop'

$stageRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '.release-staging'))
$distRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'dist'))
$target = [IO.Path]::GetFullPath((Join-Path $distRoot 'Mono'))
$stageBuild = Join-Path $stageRoot 'Mono'
$manifestPath = Join-Path $PSScriptRoot 'mono.manifest'
$iconPath = Join-Path $PSScriptRoot 'assets\mono.ico'

if (-not $stageRoot.StartsWith($PSScriptRoot + [IO.Path]::DirectorySeparatorChar) -or
    (Split-Path $stageRoot -Leaf) -ne '.release-staging') {
  throw 'Unsafe staging path. Build stopped.'
}
if (Test-Path -LiteralPath $stageRoot) {
  Remove-Item -LiteralPath $stageRoot -Recurse -Force
}

python -m PyInstaller `
  --noconfirm `
  --clean `
  --windowed `
  --name Mono `
  --manifest $manifestPath `
  --icon $iconPath `
  --add-data "$iconPath;assets" `
  --distpath $stageRoot `
  --collect-all playwright `
  --collect-all bs4 `
  run_mono.py

$running = Get-CimInstance Win32_Process -Filter "Name = 'Mono.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.ExecutablePath -and [IO.Path]::GetFullPath($_.ExecutablePath) -eq (Join-Path $target 'Mono.exe') }
if ($running) {
  throw 'Mono is running. Close it normally, then run build.ps1 again. Existing data was not changed.'
}

New-Item -ItemType Directory -Path $distRoot -Force | Out-Null
$backupRoot = Join-Path $distRoot ('Mono-backup-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$oldExe = Join-Path $target 'Mono.exe'
$oldInternal = Join-Path $target '_internal'
if ((Test-Path -LiteralPath $oldExe) -or (Test-Path -LiteralPath $oldInternal)) {
  New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
  if (Test-Path -LiteralPath $oldExe) {
    Move-Item -LiteralPath $oldExe -Destination $backupRoot
  }
  if (Test-Path -LiteralPath $oldInternal) {
    Move-Item -LiteralPath $oldInternal -Destination $backupRoot
  }
}

New-Item -ItemType Directory -Path $target -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $stageBuild 'Mono.exe') -Destination $target -Force
Copy-Item -LiteralPath (Join-Path $stageBuild '_internal') -Destination $target -Recurse -Force
Copy-Item -LiteralPath $iconPath -Destination (Join-Path $target 'Mono.ico') -Force

Write-Host "Mono updated: $target\Mono.exe"
Write-Host 'MonoData login state and database were preserved.'
if (Test-Path -LiteralPath $backupRoot) {
  Write-Host "Previous app backup: $backupRoot"
}
if (Test-Path -LiteralPath $stageRoot) {
  Remove-Item -LiteralPath $stageRoot -Recurse -Force
}
