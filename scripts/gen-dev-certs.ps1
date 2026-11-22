$ErrorActionPreference = "Stop"

$certDir = Join-Path $PSScriptRoot "..\nginx\certs"
New-Item -ItemType Directory -Force -Path $certDir | Out-Null

$crtPath = Join-Path $certDir "localhost.crt"
$keyPath = Join-Path $certDir "localhost.key"

if ((Test-Path $crtPath) -and (Test-Path $keyPath)) {
    Write-Host "[certs] Self-signed dev certificates already exist in $certDir"
    exit 0
}

$openssl = (Get-Command openssl -ErrorAction SilentlyContinue).Source
if (-not $openssl) {
    $gitOpenSsl = "C:\Program Files\Git\usr\bin\openssl.exe"
    if (Test-Path $gitOpenSsl) {
        $openssl = $gitOpenSsl
    } else {
        throw "OpenSSL not found. Install OpenSSL or Git for Windows."
    }
}

& $openssl req -x509 -nodes -newkey rsa:2048 -days 365 `
    -keyout $keyPath `
    -out $crtPath `
    -subj "/CN=localhost/O=AIDetector Dev" `
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"

Write-Host "[certs] Generated self-signed TLS certificate in $certDir"
