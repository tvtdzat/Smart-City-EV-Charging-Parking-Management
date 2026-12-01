$ErrorActionPreference = "Stop"

Write-Host "========================================================================" -ForegroundColor Cyan
Write-Host " SMART CITY EV CHARGING & PARKING - TU DONG CAI DB, TEST VA CHAY WEB" -ForegroundColor Cyan
Write-Host "========================================================================" -ForegroundColor Cyan

# 1. Tim psql.exe
$psqlCandidates = @(
    "C:\Program Files\PostgreSQL\17\bin\psql.exe",
    "C:\Program Files\PostgreSQL\16\bin\psql.exe",
    "C:\PG17\bin\psql.exe"
)
$psql = $null
foreach ($c in $psqlCandidates) {
    if (Test-Path $c) { $psql = $c; break }
}
if (-not $psql) {
    $cmd = Get-Command psql -ErrorAction SilentlyContinue
    if ($cmd) { $psql = $cmd.Source }
}
if (-not $psql) {
    $psql = Read-Host "Khong tu tim thay psql.exe. Nhap duong dan day du toi psql.exe"
}
if (-not (Test-Path $psql)) {
    throw "Khong tim thay psql tai: $psql"
}
Write-Host "[OK] Su dung psql: $psql" -ForegroundColor Green

# 2. Nhap mat khau postgres
$pgPass = Read-Host "Nhap mat khau user 'postgres' cua PostgreSQL tren may ban (mac dinh 123456 neu bo trong)"
if ([string]::IsNullOrWhiteSpace($pgPass)) { $pgPass = "123456" }

# 3. Kiem tra psycopg
python -c "import psycopg" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[INFO] Chua co psycopg -> dang cai dat..." -ForegroundColor Yellow
    python -m pip install "psycopg[binary]"
}

# 4. Tao database sach
Write-Host "`n[1/4] Tao database smart_city_ev_phase3_review..." -ForegroundColor Yellow
& $psql "postgresql://postgres:$pgPass@127.0.0.1:5432/postgres" -c "DROP DATABASE IF EXISTS smart_city_ev_phase3_review WITH (FORCE);"
& $psql "postgresql://postgres:$pgPass@127.0.0.1:5432/postgres" -c "CREATE DATABASE smart_city_ev_phase3_review;"

# 5. Nap du lieu 42.074 ban ghi
Write-Host "`n[2/4] Nap 16 bang BCNF, triggers, views va 42.074 ban ghi..." -ForegroundColor Yellow
if (-not (Test-Path ".\seed_42k.sqlite3")) {
    python -B .\generate_30k_dataset.py --output .\seed_42k.sqlite3
}
$env:PG_DSN = "postgresql://postgres:$pgPass@127.0.0.1:5432/smart_city_ev_phase3_review"
python -B .\migrate_to_postgres.py --source .\seed_42k.sqlite3

# 6. Chay bo kiem thu tu dong
Write-Host "`n[3/4] Chay kiem thu tu dong Phase 3 (7 cum) va Phase 4 API (12 test)..." -ForegroundColor Yellow
$env:PG_TEST_DSN = "host=127.0.0.1 port=5432 user=postgres password=$pgPass dbname=smart_city_ev_phase3_review"
python -B .\verify_postgres_phase3.py
python -B .\lab2_api_server.py --pg --test

# 7. Bat server Web
Write-Host "`n[4/4] Khoi chay server Web tai http://127.0.0.1:8000/ (Bam Ctrl+C de dung)" -ForegroundColor Green
Write-Host "      -> Giao dien Web: http://127.0.0.1:8000/  (Bam 'Che do Bao ve' de thay 4 tai khoan demo, MK: 123456)" -ForegroundColor Cyan
Write-Host "      -> Swagger API:   http://127.0.0.1:8000/docs" -ForegroundColor Cyan
Write-Host "      -> Slide bao ve:  http://127.0.0.1:8000/slides`n" -ForegroundColor Cyan
python -B .\lab2_api_server.py --pg
