<#
.SYNOPSIS
    Starts a private, throwaway PostgreSQL instance for rehearsal work.

.DESCRIPTION
    Creates its own cluster under %LOCALAPPDATA% on port 5433 using the already
    installed PostgreSQL binaries. Requires no administrator rights and does not
    touch the system service on port 5432.

    Trust authentication is enabled: the instance listens on localhost only and
    holds nothing but a disposable copy of the dump.

    Data lives outside OneDrive on purpose - a synced folder corrupts a running
    database cluster.

.EXAMPLE
    .\scripts\start_local_pg.ps1
    .\scripts\start_local_pg.ps1 -Stop
#>
[CmdletBinding()]
param(
    [int]$Port = 5433,
    [string]$DataDir = "$env:LOCALAPPDATA\pg-rehearsal",
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'

$bin = 'C:\Program Files\PostgreSQL\18\bin'
$initdb = Join-Path $bin 'initdb.exe'
$pgCtl = Join-Path $bin 'pg_ctl.exe'
if (-not (Test-Path $pgCtl)) { throw "pg_ctl.exe not found at $bin." }

$logFile = Join-Path $DataDir 'server.log'

if ($Stop) {
    & $pgCtl -D $DataDir stop -m fast
    return
}

if (-not (Test-Path (Join-Path $DataDir 'PG_VERSION'))) {
    Write-Host "Creating cluster in $DataDir ..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
    & $initdb -D $DataDir -U postgres --auth=trust --encoding=UTF8 --locale=C | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "initdb failed with exit code $LASTEXITCODE." }
} else {
    Write-Host "Reusing existing cluster in $DataDir" -ForegroundColor DarkGray
}

$status = & $pgCtl -D $DataDir status 2>&1
if ($status -match 'server is running') {
    Write-Host "Already running on port $Port." -ForegroundColor Green
} else {
    Write-Host "Starting server on port $Port ..." -ForegroundColor Cyan
    & $pgCtl -D $DataDir -l $logFile -o "-p $Port -c listen_addresses=localhost" start
    if ($LASTEXITCODE -ne 0) { throw "pg_ctl start failed. See $logFile." }
}

$psql = Join-Path $bin 'psql.exe'
$check = & $psql -w -X -t -A -U postgres -h localhost -p $Port -d postgres -c 'SELECT 1;' 2>&1
if ($LASTEXITCODE -ne 0) { throw "Server started but is not accepting connections: $check" }

Write-Host "`nPrivate Postgres ready: postgresql://postgres@localhost:$Port/postgres" -ForegroundColor Green
Write-Host "Stop it later with: .\scripts\start_local_pg.ps1 -Stop" -ForegroundColor DarkGray
