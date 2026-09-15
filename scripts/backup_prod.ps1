<#
.SYNOPSIS
    Takes a verified pre-deploy backup of the production Postgres database.

.DESCRIPTION
    Writes both a custom-format dump (for pg_restore) and a plain SQL dump into
    ./backups, then verifies each one is non-empty and readable.

    Pass the connection string via the PGURL environment variable so the password
    never lands in your PowerShell history:

        $env:PGURL = Read-Host "Railway DATABASE_PUBLIC_URL"
        .\scripts\backup_prod.ps1

.NOTES
    pg_dump writes the files itself via -f. Never use PowerShell '>' redirection
    for a dump: it produces UTF-16LE output that later tooling mis-reads.
#>
[CmdletBinding()]
param(
    [string]$Url = $env:PGURL,
    [string]$OutDir = (Join-Path $PSScriptRoot '..\backups')
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($Url)) {
    throw "No connection string. Set `$env:PGURL to the Railway DATABASE_PUBLIC_URL first."
}

function Resolve-PgTool {
    param([Parameter(Mandatory)][string]$Name)

    $onPath = Get-Command $Name -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }

    $candidates = Get-ChildItem -Path 'C:\Program Files\PostgreSQL', 'C:\Program Files (x86)\PostgreSQL' `
        -Filter "$Name.exe" -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.DirectoryName -like '*\bin' } |
        Sort-Object { [int]($_.FullName -replace '.*\\PostgreSQL\\(\d+)\\.*', '$1') } -Descending

    if (-not $candidates) { throw "Could not find $Name.exe. Install the PostgreSQL client tools." }
    return $candidates[0].FullName
}

$pgDump    = Resolve-PgTool -Name 'pg_dump'
$pgRestore = Resolve-PgTool -Name 'pg_restore'

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path $OutDir).Path

$stamp    = Get-Date -Format 'yyyyMMdd-HHmmss'
$dumpFile = Join-Path $OutDir "feeding-$stamp.dump"
$sqlFile  = Join-Path $OutDir "feeding-$stamp.sql"

Write-Host "Using   : $pgDump" -ForegroundColor DarkGray
Write-Host "Output  : $OutDir" -ForegroundColor DarkGray

Write-Host "`n[1/3] Custom-format dump ..." -ForegroundColor Cyan
& $pgDump --dbname=$Url --format=custom --no-owner --no-privileges --file=$dumpFile
if ($LASTEXITCODE -ne 0) { throw "pg_dump (custom) failed with exit code $LASTEXITCODE." }

Write-Host "[2/3] Plain SQL dump ..." -ForegroundColor Cyan
& $pgDump --dbname=$Url --format=plain --encoding=UTF8 --no-owner --no-privileges --file=$sqlFile
if ($LASTEXITCODE -ne 0) { throw "pg_dump (plain) failed with exit code $LASTEXITCODE." }

Write-Host "[3/3] Verifying ..." -ForegroundColor Cyan
foreach ($f in @($dumpFile, $sqlFile)) {
    $size = (Get-Item $f).Length
    if ($size -lt 1024) { throw "$f is only $size bytes - the backup is not usable." }
    Write-Host ("  {0,-40} {1,10:N0} bytes" -f (Split-Path $f -Leaf), $size)
}

$tables = (& $pgRestore --list $dumpFile | Select-String -Pattern 'TABLE DATA').Count
if ($LASTEXITCODE -ne 0) { throw "pg_restore --list could not read $dumpFile - the archive is corrupt." }
if ($tables -eq 0) { throw "$dumpFile contains no table data." }
Write-Host "  archive readable, $tables tables with data" -ForegroundColor Green

Write-Host "`nBackup OK." -ForegroundColor Green
Write-Host "Restore into a scratch DB with:" -ForegroundColor DarkGray
Write-Host "  pg_restore --dbname=<scratch-url> --no-owner --no-privileges `"$dumpFile`"" -ForegroundColor DarkGray
