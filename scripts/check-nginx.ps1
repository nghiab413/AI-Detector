$ErrorActionPreference = "Stop"

Write-Host "[1/4] Validating Nginx configuration syntax (nginx -t)..."
docker compose exec -T nginx nginx -t

Write-Host "[2/4] Checking HTTP -> HTTPS redirect on port 80..."
$httpHeaders = (curl.exe -sS -I http://localhost/api/v1/health) -join "`n"
if ($httpHeaders -notmatch "301 Moved Permanently") { throw "Expected 301 redirect on HTTP. Got:`n$httpHeaders" }
if ($httpHeaders -notmatch "Location:\s*https://") { throw "Missing HTTPS Location header" }

Write-Host "[3/4] Checking HTTPS health endpoint & security headers on port 443..."
$httpsOut = (curl.exe -skS -i https://localhost/api/v1/health) -join "`n"
$requiredHeaders = @(
    "strict-transport-security:",
    "content-security-policy:",
    "x-content-type-options:\s*nosniff",
    "x-frame-options:\s*DENY",
    "referrer-policy:"
)
foreach ($pattern in $requiredHeaders) {
    if ($httpsOut -notmatch $pattern) {
        throw "Missing required security header matching: $pattern"
    }
}
if ($httpsOut -match "server:\s*nginx/\d") {
    throw "Nginx version leaked in Server header!"
}
if ($httpsOut -notmatch '"status"\s*:\s*"ok"') {
    throw "Health endpoint did not return status=ok"
}

Write-Host "[4/4] Checking unknown path returns 404..."
$status404 = curl.exe -skS -o NUL -w "%{http_code}" https://localhost/internal-forbidden-path
if ($status404 -ne "404") {
    throw "Expected 404 for unknown path, got $status404"
}

Write-Host "[OK] All Nginx config & security header checks passed."
