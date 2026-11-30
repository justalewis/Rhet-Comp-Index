#Requires -Version 5.1
<#
.SYNOPSIS
    Re-harvest reference lists that changed on CrossRef after Pinakes harvested them (e.g. a references backfill).

.DESCRIPTION
    The weekly maintenance task already does this every Sunday (step 13, ref_refresh.py). Run this script when you
    don't want to wait for Sunday -- say, right after a journal's references deposit goes live:
      1. takes a verified online backup (Backup-Pinakes.ps1 -Label before-ref-refresh), unless -DryRun,
      2. runs ref_refresh.py with the venv Python,
      3. restarts the service so the cached sidebar / coverage numbers refresh (unless -DryRun or -NoRestart).

    With no -Journal it checks every CrossRef journal and re-harvests only articles CrossRef re-deposited since their
    last harvest. -Journal limits it to one journal (exact articles.journal name); add -Force to re-harvest every
    article of that journal regardless of timestamps. Roughly one second per re-harvested article.
    The log is <root>\logs\ref-refresh.log. Safe to re-run.

.EXAMPLE
    .\Refresh-References.ps1 -DryRun                               # what would be re-harvested
    .\Refresh-References.ps1                                       # every journal
    .\Refresh-References.ps1 -Journal "Journal of Writing Research"
    Get-Content C:\Pinakes\logs\ref-refresh.log -Wait               # watch it
#>

[CmdletBinding()]
param(
    [string]$Journal,
    [switch]$Force,
    [switch]$DryRun,
    [switch]$NoRestart
)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\Pinakes.Common.ps1"

if ($Force -and -not $Journal) { throw "-Force needs -Journal (it re-harvests every article of that journal)." }
if (-not (Test-Path $PinakesPython)) { throw "venv Python not found: $PinakesPython" }
if (-not (Test-Path $PinakesDbPath)) { throw "Database not found: $PinakesDbPath" }
$script = Join-Path $PinakesAppDir 'ref_refresh.py'
if (-not (Test-Path $script)) { throw "Script not found ($script). Run Update-Pinakes.ps1 first." }
if (-not (Test-Path $PinakesLogDir)) { New-Item -ItemType Directory -Path $PinakesLogDir -Force | Out-Null }

if (-not $DryRun) {
    Write-PinakesLog "Backing up the database before the reference refresh..."
    & "$PSScriptRoot\Backup-Pinakes.ps1" -Label before-ref-refresh
    if ($LASTEXITCODE -ne 0) { throw "Backup failed; not changing anything." }
}

$pyArgs = @($script)
if ($Journal) { $pyArgs += @('--journal', $Journal) }
if ($Force)   { $pyArgs += '--force' }
if ($DryRun)  { $pyArgs += '--dry-run' }

$log = Join-Path $PinakesLogDir 'ref-refresh.log'
$env:DB_PATH    = $PinakesDbPath
$env:PYTHONPATH = $PinakesAppDir
$env:PYTHONIOENCODING = 'utf-8'
Write-PinakesLog "Refreshing references (log: $log)."
Push-Location $PinakesAppDir
# Windows PowerShell 5.1 turns every stderr line from a native program into an ErrorRecord, and Python's logging
# writes INFO to stderr; relax 'Stop' for this one call and judge success by the exit code (see Load-WLN.ps1).
$prevEap = $ErrorActionPreference
$prevEnc = [Console]::OutputEncoding
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$exit = 0
try {
    & $PinakesPython @pyArgs 2>&1 | ForEach-Object { "$_" } | Tee-Object -FilePath $log
    $exit = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $prevEap
    [Console]::OutputEncoding = $prevEnc
    Pop-Location
}
if ($exit -ne 0) { Write-Warning "ref_refresh.py exited with code $exit (some articles errored; see $log). Re-running is safe." }

if (-not $DryRun -and -not $NoRestart) {
    Write-PinakesLog "Restarting $PinakesService so cached sidebar / coverage numbers refresh..."
    Restart-Service $PinakesService
    Start-Sleep -Seconds 8
}
Write-PinakesLog "Done. Check $PinakesPublicUrl and run Test-PinakesHealth.ps1"
