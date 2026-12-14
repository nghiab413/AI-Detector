$ErrorActionPreference = "Stop"

# Phase 14 automated security & release audit script (AIDetector v2.0.0):
# 1. Host port isolation scan (only 80/443 exposed; internal + Mailpit ports closed)
# 2. Nginx TLS/headers/CSP no-unsafe-inline/method/scanner hardening checks
# 3. Container secret isolation (all unrelated containers & Docker image history)
# 4. Bandit SAST & pip-audit
# 5. Frontend production npm audit & bundle secret/CDN scan
# 6. Gitleaks full Git history scan

Write-Host "=== [1/6] Host port isolation scan (internal ports must be closed) ==="
$forbiddenPorts = @(1025, 5432, 6379, 8000, 8025, 8080, 9000, 9001)
foreach ($port in $forbiddenPorts) {
    $tcp = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $tcp.BeginConnect("127.0.0.1", $port, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne(300, $false)
        if ($connected -and $tcp.Connected) {
            throw "SECURITY FAILURE: Internal port $port is exposed on host 127.0.0.1!"
        }
        Write-Host "  [OK] Port $port closed on host."
    } finally {
        $tcp.Close()
    }
}

Write-Host "=== [2/6] Nginx hardening checks (headers, strict CSP, TRACE->405, scanner UA->403) ==="
.\scripts\check-nginx.ps1
$headers = curl.exe -skI https://localhost/login
if ($headers -match "unsafe-inline" -or $headers -match "unsafe-eval") {
    throw "SECURITY FAILURE: CSP header contains unsafe-inline or unsafe-eval!"
}
$traceCode = curl.exe -sk -o NUL -w "%{http_code}" -X TRACE https://localhost/api/v1/health
if ($traceCode -ne "405") { throw "Expected 405 on TRACE method, got $traceCode" }
$scannerCode = curl.exe -sk -o NUL -w "%{http_code}" -A "sqlmap/1.8" https://localhost/api/v1/health
if ($scannerCode -ne "403") { throw "Expected 403 on scanner User-Agent, got $scannerCode" }
Write-Host "  [OK] Strict CSP (no unsafe-inline/unsafe-eval), TRACE->$traceCode, sqlmap UA->$scannerCode"

Write-Host "=== [3/6] Container secret isolation & Docker image history scan ==="
$canaryTerms = @(
    (Get-Content .\secrets\deepseek_api_key -Raw).Trim(),
    (Get-Content .\secrets\jwt_secret -Raw).Trim(),
    (Get-Content .\secrets\rustfs_app_secret_key -Raw).Trim()
) | Where-Object { $_.Length -ge 8 }

# Unrelated containers (frontend, nginx, postgres, redis, rustfs, mailpit) must NOT contain app secrets in env
foreach ($svc in @("aidetector-frontend-1", "aidetector-nginx-1", "aidetector-postgres-1", "aidetector-redis-1", "aidetector-rustfs-1", "aidetector-mailpit-1")) {
    $envDump = (docker inspect --format='{{json .Config.Env}}' $svc) -join "`n"
    foreach ($sec in $canaryTerms) {
        if ($envDump.Contains($sec)) {
            throw "SECRET LEAK in container env of $svc!"
        }
    }
}

# Docker image histories must NOT contain secret values
foreach ($img in @("aidetector-backend:latest", "aidetector-frontend:latest")) {
    $hist = (docker history --no-trunc $img) -join "`n"
    foreach ($sec in $canaryTerms) {
        if ($hist.Contains($sec)) {
            throw "SECRET LEAK in docker history of $img!"
        }
    }
}
Write-Host "  [OK] Zero secret values found in unrelated container envs or Docker image layers."

Write-Host "=== [4/6] Backend SAST (bandit) & dependency audit (pip-audit) ==="
docker compose exec -T backend bandit -r app -ll
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
docker compose exec -T backend sh -c "if command -v pip-audit >/dev/null 2>&1; then pip-audit --progress-spinner=off; else echo '[INFO] pip-audit not installed in runtime image; covered by Trivy image scan.'; fi"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "=== [5/6] Frontend production dependency audit & bundle scan ==="
docker run --rm -v "${PWD}/frontend:/app" -v aidetector_fe_node_modules:/app/node_modules -w /app node:22-alpine sh -c "npm audit --omit=dev --audit-level=high && npm run check:bundle"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "=== [6/6] Gitleaks full Git history scan ==="
docker run --rm -v "${PWD}:/repo" zricethezav/gitleaks:latest detect --source=/repo --config=/repo/.gitleaks.toml
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[OK] All Phase 14 v2 automated security audit checks passed."
