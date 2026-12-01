@echo off
setlocal
set "SMART_CITY_EV_RUN_FILE=%~f0"
powershell.exe -NoLogo -NoProfile -Command "$source = [IO.File]::ReadAllText($env:SMART_CITY_EV_RUN_FILE); $code = ($source -split '(?m)^# POWERSHELL\r?$', 2)[1]; & ([ScriptBlock]::Create($code))"
set "RUN_EXIT=%ERRORLEVEL%"
if not "%RUN_EXIT%"=="0" if not "%SMART_CITY_EV_NO_BROWSER%"=="1" pause
exit /b %RUN_EXIT%
# POWERSHELL

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $env:SMART_CITY_EV_RUN_FILE
$state = Join-Path $env:LOCALAPPDATA 'SmartCityEV\QuickRun'
$pgData = Join-Path $state 'postgres'
$pgPort = 55433
$dbName = 'smart_city_ev_phase3_run'

function Test-DemoWeb([int]$Port) {
    $url = "http://127.0.0.1:$Port"
    try {
        $health = Invoke-RestMethod "$url/api/health" -UseBasicParsing -TimeoutSec 2
        if ($health.database -notmatch 'PostgreSQL .*\(smart_city_ev_phase3_(run|sim_[0-9a-f]{8})\s') { return $false }
        $spec = Invoke-RestMethod "$url/openapi.json" -UseBasicParsing -TimeoutSec 2
        return $null -ne $spec.paths.PSObject.Properties['/api/simulations']
    } catch { return $false }
}

function Test-LocalPort([int]$Port) {
    $socket = New-Object Net.Sockets.TcpClient
    try { $socket.Connect('127.0.0.1', $Port); return $true }
    catch [Net.Sockets.SocketException] { return $false }
    finally { $socket.Dispose() }
}

function Open-Demo([int]$Port) {
    $url = "http://127.0.0.1:$Port/"
    Write-Host "Smart City EV: $url" -ForegroundColor Green
    if ($env:SMART_CITY_EV_NO_BROWSER -ne '1') { Start-Process $url }
}

function Get-PgBin {
    if ($env:PG_BIN -and (Test-Path -LiteralPath (Join-Path $env:PG_BIN 'pg_ctl.exe'))) { return $env:PG_BIN }
    $versions = Get-ChildItem -LiteralPath (Join-Path $env:ProgramFiles 'PostgreSQL') -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^\d+$' -and [int]$_.Name -ge 17 } |
        Sort-Object { [int]$_.Name } -Descending
    $versionFile = Join-Path $pgData 'PG_VERSION'
    if (Test-Path -LiteralPath $versionFile) {
        $major = (Get-Content -LiteralPath $versionFile -Raw).Trim()
        $versions = $versions | Where-Object Name -eq $major
    }
    foreach ($version in $versions) {
        $bin = Join-Path $version.FullName 'bin'
        if (Test-Path -LiteralPath (Join-Path $bin 'pg_ctl.exe')) { return $bin }
    }
    $command = Get-Command pg_ctl.exe -ErrorAction SilentlyContinue
    if ($command) { return Split-Path -Parent $command.Source }
    throw 'Can PostgreSQL 17+ hoac duong dan PG_BIN toi thu muc bin cua PostgreSQL.'
}

function Get-LocalPassword {
    Add-Type -AssemblyName System.Security
    $secretPath = Join-Path $state 'postgres-password.dpapi'
    $scope = [Security.Cryptography.DataProtectionScope]::CurrentUser
    if (-not (Test-Path -LiteralPath $secretPath)) {
        if (Test-Path -LiteralPath (Join-Path $pgData 'PG_VERSION')) { throw 'Thieu tep mat khau cho CSDL demo da khoi tao.' }
        $bytes = New-Object byte[] 32
        $random = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $random.GetBytes($bytes) } finally { $random.Dispose() }
        [IO.File]::WriteAllBytes($secretPath, [Security.Cryptography.ProtectedData]::Protect($bytes, $null, $scope))
    }
    $bytes = [Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($secretPath), $null, $scope)
    return [Convert]::ToBase64String($bytes)
}

function Start-Demo {
    $ports = 8002..8009
    if ($env:SMART_CITY_EV_WEB_PORT) { $ports = @([int]$env:SMART_CITY_EV_WEB_PORT) }
    foreach ($port in $ports) {
        if (Test-DemoWeb $port) { Open-Demo $port; return }
    }
    $webPort = $ports | Where-Object { -not (Test-LocalPort $_) } | Select-Object -First 1
    if (-not $webPort) { throw 'Khong co cong web trong de khoi dong.' }

    Set-Location -LiteralPath $project
    $python = (Get-Command python.exe -ErrorAction Stop).Source
    $pgBin = Get-PgBin
    # Use the installed PostgreSQL client library; bundled Python DLLs may be
    # blocked by Windows Application Control. Child processes inherit this.
    $env:PG_BIN = $pgBin
    $env:PATH = $pgBin + [IO.Path]::PathSeparator + $env:PATH
    $env:PSYCOPG_IMPL = 'python'
    & $python -B -c 'import psycopg, sys; assert sys.version_info >= (3,10)'
    if ($LASTEXITCODE -ne 0) { throw 'Khong nap duoc psycopg/libpq. Can Python 3.10+, python -m pip install psycopg, va libpq.dll trong thu muc bin PostgreSQL.' }
    $pgCtl = Join-Path $pgBin 'pg_ctl.exe'
    $psql = Join-Path $pgBin 'psql.exe'
    if (-not (Test-Path -LiteralPath $psql)) { throw 'Khong tim thay psql.exe trong thu muc PostgreSQL.' }
    New-Item -ItemType Directory -Path $state -Force | Out-Null
    $env:PGPASSWORD = Get-LocalPassword
    if (-not (Test-Path -LiteralPath (Join-Path $pgData 'PG_VERSION'))) {
        if (Test-LocalPort $pgPort) { throw "Cong PostgreSQL $pgPort dang duoc chuong trinh khac su dung." }
        Write-Host 'Khoi tao PostgreSQL demo cho lan chay dau tien...' -ForegroundColor Cyan
        $passwordFile = Join-Path $state ('init-password-' + [Guid]::NewGuid().ToString('N') + '.txt')
        try {
            [IO.File]::WriteAllText($passwordFile, $env:PGPASSWORD)
            & (Join-Path $pgBin 'initdb.exe') -D $pgData -U postgres --auth=scram-sha-256 "--pwfile=$passwordFile" --locale=C --encoding=UTF8 --no-instructions
            if ($LASTEXITCODE -ne 0) { throw 'Khoi tao PostgreSQL demo that bai.' }
        } finally {
            if (Test-Path -LiteralPath $passwordFile) { Remove-Item -LiteralPath $passwordFile }
        }
    }
    & $pgCtl -D $pgData status | Out-Null
    if ($LASTEXITCODE -ne 0) {
        if (Test-LocalPort $pgPort) { throw "Cong PostgreSQL $pgPort dang duoc chuong trinh khac su dung." }
        & $pgCtl -D $pgData -l (Join-Path $state 'postgres.log') -o "-p $pgPort -h 127.0.0.1" -w start
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL demo khong khoi dong. Xem $state\postgres.log." }
    }

    $pgArgs = @('-X', '-w', '-qAt', '-v', 'ON_ERROR_STOP=1', '-h', '127.0.0.1', '-p', $pgPort, '-U', 'postgres')
    $existing = & $psql @pgArgs -d postgres -c "SELECT 1 FROM pg_database WHERE datname = '$dbName';"
    if ($LASTEXITCODE -ne 0) { throw 'Khong ket noi duoc toi PostgreSQL demo.' }
    if ($existing -ne '1') {
        & $psql @pgArgs -d postgres -c "CREATE DATABASE $dbName;"
        if ($LASTEXITCODE -ne 0) { throw 'Tao co so du lieu demo that bai.' }
    }
    $ready = & $psql @pgArgs -d $dbName -c "SELECT to_regclass('public.v_billing_invoices_summary') IS NOT NULL;"
    if ($LASTEXITCODE -ne 0) { throw 'Khong kiem tra duoc luoc do demo.' }
    $env:PG_DSN = "postgresql://postgres@127.0.0.1:$pgPort/$dbName"
    $env:PYTHONUTF8 = '1'
    if ($ready -ne 't') {
        Write-Host 'Dang nap du lieu mau cho lan chay dau tien...' -ForegroundColor Cyan
        & $python -B .\migrate_to_postgres.py --source .\seed_42k.sqlite3
        if ($LASTEXITCODE -ne 0) { throw 'Nap du lieu demo that bai.' }
    }

    $env:USE_POSTGRES = '1'
    $env:PYTHONUNBUFFERED = '1'
    $env:SMART_CITY_EV_LISTEN_PORT = [string]$webPort
    $server = "import os; from lab2_api_server import SmartCityEVServer, SmartCityEVAPIHandler; SmartCityEVServer(('127.0.0.1', int(os.environ['SMART_CITY_EV_LISTEN_PORT'])), SmartCityEVAPIHandler).serve_forever()"
    $web = Start-Process -FilePath $python -ArgumentList ('-B -c "' + $server + '"') -WorkingDirectory $project `
        -RedirectStandardOutput (Join-Path $state 'web.log') -RedirectStandardError (Join-Path $state 'web-error.log') -WindowStyle Hidden -PassThru
    for ($attempt = 0; $attempt -lt 8; $attempt++) {
        if ($web.HasExited) { break }
        if (Test-DemoWeb $webPort) { Open-Demo $webPort; return }
        Start-Sleep -Milliseconds 500
    }
    throw "Web demo chua san sang. Xem $state\web-error.log."
}

$mutex = New-Object Threading.Mutex($false, 'Local\SmartCityEV-QuickRun')
$locked = $false
try {
    try { $locked = $mutex.WaitOne(60000) }
    catch [Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) { throw 'Mot cua so RUN khac dang khoi dong. Hay thu lai sau.' }
    Start-Demo
    exit 0
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
