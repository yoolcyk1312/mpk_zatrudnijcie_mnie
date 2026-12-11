param([Parameter(Mandatory=$true)][ValidateSet('A','B')][string]$Rola)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$name = 'mpk_od_zera_' + $Rola.ToLowerInvariant()
$bind = '127.0.0.1'
if ($Rola -eq 'B') {
    $ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
    $bind = (& $ts ip -4 | Select-Object -First 1)
    if ($LASTEXITCODE -ne 0 -or $bind -notmatch '^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.\d{1,3}\.\d{1,3}$') {
        throw 'Połącz Tailscale z siecią projektu i ponów start.'
    }
}
docker info --format '{{.OSType}}' | Out-Host
if ($LASTEXITCODE -ne 0) { throw 'Otwórz Docker Desktop i poczekaj na uruchomienie silnika Linux.' }
$cfg = Join-Path $PSScriptRoot '.env'
if (!(Test-Path -LiteralPath $cfg)) {
    $volumes = docker volume ls --format '{{.Name}}'
    if ($LASTEXITCODE -ne 0) { throw 'Nie można odczytać listy wolumenów.' }
    if ($volumes -contains ("${name}_oracle-data")) { throw 'Istnieje wolumen tej instalacji. Przywróć odpowiadający mu plik .env.' }
    $secure = Read-Host "Ustal hasło SYSTEM dla komputera $Rola (12-30 liter i cyfr, mała i duża litera oraz cyfra)" -AsSecureString
    $secret = [System.Net.NetworkCredential]::new('', $secure).Password
    if ($secret -cnotmatch '^(?=.*[a-z])(?=.*[A-Z])(?=.*[0-9])[A-Za-z0-9]{12,30}$') { throw 'Hasło nie spełnia podanych warunków.' }
    [IO.File]::WriteAllLines($cfg, [string[]]@("ORACLE_PWD=$secret","MPK_ROLE=$Rola"), [Text.UTF8Encoding]::new($false))
}
if ((Get-Content -LiteralPath $cfg) -notcontains "MPK_ROLE=$Rola") { throw 'Ten folder należy do innej roli.' }
$env:ORACLE_BIND_IP = $bind
docker compose -p $name up -d --wait --wait-timeout 1200
if ($LASTEXITCODE -ne 0) { throw "Sprawdź Docker Desktop i logi: docker compose -p $name logs --tail 60 oracle" }
Write-Host "Oracle $Rola gotowy. Adres: ${bind}:1521/FREEPDB1"
