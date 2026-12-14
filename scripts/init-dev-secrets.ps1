$ErrorActionPreference = "Stop"

$secretDir = Join-Path $PSScriptRoot "..\secrets"
New-Item -ItemType Directory -Force -Path $secretDir | Out-Null

function New-RandomHex([int]$ByteLength = 32) {
    $bytes = New-Object byte[] $ByteLength
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    } finally {
        $rng.Dispose()
    }
    return ([System.BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
}

function Write-SecretIfMissing([string]$Name, [string]$Value) {
    $path = Join-Path $secretDir $Name
    if (-not (Test-Path $path)) {
        [System.IO.File]::WriteAllText($path, $Value, [System.Text.UTF8Encoding]::new($false))
        Write-Host "[secrets] Created $path"
    } else {
        Write-Host "[secrets] Exists $path (skipping)"
    }
}

Write-SecretIfMissing "db_password" (New-RandomHex 32)
Write-SecretIfMissing "redis_password" (New-RandomHex 32)
Write-SecretIfMissing "jwt_secret" (New-RandomHex 32)
Write-SecretIfMissing "rustfs_root_user" "rustfsrootdev"
Write-SecretIfMissing "rustfs_root_password" (New-RandomHex 32)
Write-SecretIfMissing "rustfs_app_access_key" "aidetectorappdev"
Write-SecretIfMissing "rustfs_app_secret_key" (New-RandomHex 32)
Write-SecretIfMissing "deepseek_api_key" "replace-with-deepseek-api-key"
Write-SecretIfMissing "oauth_google_client_secret" "dev-oauth-google-unconfigured"
Write-SecretIfMissing "oauth_facebook_app_secret" "dev-oauth-facebook-unconfigured"

Write-Host "[secrets] Local dev secrets ready in $secretDir (gitignored)"
