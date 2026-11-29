# Updates the MongoDB Atlas password in smart_khata_backend\.env and tests the connection.
# The password is typed hidden and is never printed. Special characters are URL-encoded.
# Usage (from the FYP folder):  powershell -ExecutionPolicy Bypass -File smart_khata_backend\scripts\set_atlas_password.ps1

$envPath = Join-Path $PSScriptRoot "..\.env"
$lines = Get-Content $envPath -Encoding UTF8
$idx = -1
for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i] -like "MONGO_URI=*") { $idx = $i } }
if ($idx -lt 0) { Write-Host "MONGO_URI not found in .env"; exit 1 }

$uri = $lines[$idx].Substring("MONGO_URI=".Length)
if ($uri -notmatch '^(mongodb(\+srv)?://)([^:/@]+):([^@]*)@(.*)$') { Write-Host "MONGO_URI has no user:password part"; exit 1 }
$prefix = $Matches[1]; $user = $Matches[3]; $rest = $Matches[5]

$newUser = Read-Host "Atlas database username [$user]"
if ($newUser) { $user = $newUser }
$secure = Read-Host "New Atlas database password for $user" -AsSecureString
$plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
if (-not $plain) { Write-Host "No password entered, nothing changed."; exit 1 }

$lines[$idx] = "MONGO_URI=$prefix$([uri]::EscapeDataString($user)):$([uri]::EscapeDataString($plain))@$rest"
$plain = $null
Set-Content -Path $envPath -Value $lines -Encoding UTF8
Write-Host ".env updated. Testing the connection..."

Push-Location (Join-Path $PSScriptRoot "..")
py -3.13 scripts\check_atlas.py
if ($LASTEXITCODE -ne 0) { Write-Host "Connection failed. Check the username/password in Atlas > Database Access, and your IP in Network Access." }
Pop-Location
