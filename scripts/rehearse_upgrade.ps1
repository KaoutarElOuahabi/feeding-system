<#
.SYNOPSIS
    Rehearses the production DB upgrade on a local throwaway copy. Touches nothing remote.

.DESCRIPTION
    1. Restores the newest backups/*.dump into a local scratch database
    2. Records row counts and the starting alembic revision
    3. Runs 'alembic upgrade head' against that copy, timing it
    4. Re-checks row counts and confirms the new columns exist

    The scratch database is dropped and recreated on every run. It must be named
    distinctly from anything real - see $ScratchDb.

.EXAMPLE
    .\scripts\rehearse_upgrade.ps1
#>
[CmdletBinding()]
param(
    [string]$ScratchDb = 'feeding_rehearsal',
    [string]$PgHost = 'localhost',
    [int]$Port = 5433,
    [string]$SuperUser = 'postgres',
    [string]$DumpFile,
    # The private rehearsal cluster uses trust auth, so no password is needed.
    [switch]$AskPassword
)

$ErrorActionPreference = 'Stop'

if ($ScratchDb -notmatch 'rehearsal') {
    throw "Refusing to run: scratch DB name '$ScratchDb' must contain 'rehearsal' to prove it is disposable."
}

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '..')
$backupDir = Join-Path $repoRoot 'backups'

if (-not $DumpFile) {
    $DumpFile = Get-ChildItem $backupDir -Filter '*.dump' -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $DumpFile -or -not (Test-Path $DumpFile)) { throw "No .dump file found in $backupDir." }

function Resolve-PgTool {
    param([Parameter(Mandatory)][string]$Name)
    $onPath = Get-Command $Name -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }
    $found = Get-ChildItem -Path 'C:\Program Files\PostgreSQL', 'C:\Program Files (x86)\PostgreSQL' `
        -Filter "$Name.exe" -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.DirectoryName -like '*\bin' } | Select-Object -First 1
    if (-not $found) { throw "Could not find $Name.exe." }
    return $found.FullName
}

$psql = Resolve-PgTool 'psql'
$pgRestore = Resolve-PgTool 'pg_restore'
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "Virtualenv python not found at $python." }

if ($AskPassword) {
    $secure = Read-Host "Local postgres password for user '$SuperUser'" -AsSecureString
    $env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
}

$scratchUrl = "postgresql://$SuperUser@${PgHost}:$Port/$ScratchDb"

function Invoke-Psql {
    param([string]$Db, [string]$Sql)
    # Native stderr (NOTICE/INFO) must not terminate the script; trust the exit code.
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $psql -w -X -q -t -A -v ON_ERROR_STOP=1 -U $SuperUser -h $PgHost -p $Port -d $Db -c $Sql 2>&1
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($LASTEXITCODE -ne 0) { throw "psql failed: $($out -join "`n")" }
    return ($out | Where-Object { $_ -notmatch '^(NOTICE|WARNING|INFO)' })
}

Write-Host "Dump    : $DumpFile" -ForegroundColor DarkGray
Write-Host "Scratch : $ScratchDb" -ForegroundColor DarkGray

Write-Host "`n[1/5] Recreating scratch database ..." -ForegroundColor Cyan
Invoke-Psql -Db 'postgres' -Sql "DROP DATABASE IF EXISTS $ScratchDb;" | Out-Null
Invoke-Psql -Db 'postgres' -Sql "CREATE DATABASE $ScratchDb;" | Out-Null

Write-Host "[2/5] Restoring production dump ..." -ForegroundColor Cyan
$prev = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $pgRestore --dbname=$scratchUrl --no-owner --no-privileges --no-comments $DumpFile 2>&1 | Out-Null
$restoreExit = $LASTEXITCODE
$ErrorActionPreference = $prev
if ($restoreExit -ne 0) { throw "pg_restore failed with exit code $restoreExit." }

$before = Invoke-Psql -Db $ScratchDb -Sql @"
SELECT string_agg(t || '=' || c, ', ' ORDER BY t) FROM (
  SELECT 'users' t, count(*) c FROM users
  UNION ALL SELECT 'requests', count(*) FROM requests
  UNION ALL SELECT 'request_lines', count(*) FROM request_lines
  UNION ALL SELECT 'scans', count(*) FROM scans
  UNION ALL SELECT 'materials', count(*) FROM materials
  UNION ALL SELECT 'production_lines', count(*) FROM production_lines
) x;
"@
$before = ($before | Out-String).Trim()
$revBefore = ((Invoke-Psql -Db $ScratchDb -Sql "SELECT version_num FROM alembic_version;") | Out-String).Trim()

Write-Host "  restored revision : $revBefore" -ForegroundColor Green
Write-Host "  row counts        : $before" -ForegroundColor Green

Write-Host "`n[3/5] Running alembic upgrade head ..." -ForegroundColor Cyan
Push-Location (Join-Path $repoRoot 'backend')
$env:DATABASE_URL = $scratchUrl
$prev = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$sw = [Diagnostics.Stopwatch]::StartNew()
& $python -m alembic upgrade head 2>&1 | ForEach-Object { Write-Host "    $_" -ForegroundColor DarkGray }
$exit = $LASTEXITCODE
$sw.Stop()
$ErrorActionPreference = $prev
Remove-Item Env:\DATABASE_URL
Pop-Location
if ($exit -ne 0) { throw "alembic upgrade head FAILED (exit $exit). Production was not touched." }
Write-Host "  migration took $([math]::Round($sw.Elapsed.TotalSeconds,1))s" -ForegroundColor Green

Write-Host "`n[4/5] Verifying data survived ..." -ForegroundColor Cyan
$after = Invoke-Psql -Db $ScratchDb -Sql @"
SELECT string_agg(t || '=' || c, ', ' ORDER BY t) FROM (
  SELECT 'users' t, count(*) c FROM users
  UNION ALL SELECT 'requests', count(*) FROM requests
  UNION ALL SELECT 'request_lines', count(*) FROM request_lines
  UNION ALL SELECT 'scans', count(*) FROM scans
  UNION ALL SELECT 'materials', count(*) FROM materials
  UNION ALL SELECT 'production_lines', count(*) FROM production_lines
) x;
"@
$after = ($after | Out-String).Trim()
$revAfter = ((Invoke-Psql -Db $ScratchDb -Sql "SELECT version_num FROM alembic_version;") | Out-String).Trim()
Write-Host "  revision now : $revAfter"
Write-Host "  row counts   : $after"
if ($after -ne $before) { throw "ROW COUNTS CHANGED!`n  before: $before`n  after : $after" }
Write-Host "  row counts identical - no data lost" -ForegroundColor Green

Write-Host "`n[5/5] Confirming new columns exist ..." -ForegroundColor Cyan
$cols = Invoke-Psql -Db $ScratchDb -Sql @"
SELECT table_name || '.' || column_name FROM information_schema.columns
WHERE (table_name='request_lines' AND column_name LIKE 'no_stock%')
   OR (table_name='materials' AND column_name IN ('material_type','request_scope'))
   OR (table_name='production_lines' AND column_name='is_zone')
ORDER BY 1;
"@
$cols | ForEach-Object { Write-Host "  $_" }
if (@($cols).Count -ne 6) { throw "Expected 6 new columns, found $(@($cols).Count)." }

$env:PGPASSWORD = $null
Write-Host "`nREHEARSAL PASSED. Production untouched." -ForegroundColor Green
Write-Host "Run the app against it with:  `$env:DATABASE_URL='$scratchUrl'" -ForegroundColor DarkGray
