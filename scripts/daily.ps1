# Run `mountain daily` once and append its output to data/logs/daily.log.
#
# This script does not schedule anything. Windows Task Scheduler can call it
# every 6 hours once McKinley decides to turn that on (docs/minipc-setup.md).
#
# Usage (from any folder):
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\daily.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\daily.ps1 -DryRun
#
# Exit code: the exit code of `mountain daily` (0 only when every step is ok).

param(
    [switch]$DryRun
)

# Not 'Stop': in Windows PowerShell 5.1 a native command writing to stderr
# would then end the script before the log line and exit code are written.
$ErrorActionPreference = 'Continue'

$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$logDir = Join-Path $repo 'data\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'daily.log'

# uv: on PATH if installed normally, else the default per-user install folder.
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = Join-Path $HOME '.uv\bin\uv.exe' }
if (-not (Test-Path $uv)) {
    "$(Get-Date -Format o) uv not found (looked on PATH and at $uv)" | Out-File -Append -Encoding utf8 $log
    exit 2
}

$env:PYTHONIOENCODING = 'utf-8'
$cmdArgs = @('run', 'mountain', 'daily')
if ($DryRun) { $cmdArgs += '--dry-run' }

"==== $(Get-Date -Format o) mountain daily$(if ($DryRun) { ' --dry-run' })" | Out-File -Append -Encoding utf8 $log
& $uv @cmdArgs 2>&1 | ForEach-Object { "$_" } | Out-File -Append -Encoding utf8 $log
$code = $LASTEXITCODE
"==== exit $code" | Out-File -Append -Encoding utf8 $log
exit $code
