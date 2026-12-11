param([string]$HostB)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
Set-Location -LiteralPath $PSScriptRoot
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$out = Join-Path $PSScriptRoot ('wyniki\testy_' + $stamp)
New-Item -ItemType Directory -Force -Path $out | Out-Null
$summary = Join-Path $out 'podsumowanie.txt'
# Zapisuje status etapu kontroli do podsumowania i wyświetla go w konsoli.
function Stage($name, $status, $details) {
    $line = $name + ' | ' + $status + ' | ' + $details
    Add-Content -LiteralPath $summary -Value $line -Encoding utf8
    Write-Host $line
}
@('Przebieg kontroli MPK', (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz'), 'Komputer A: 127.0.0.1', '') |
    Set-Content -LiteralPath $summary -Encoding utf8
if ([string]::IsNullOrWhiteSpace($HostB)) {
    $HostB = (Read-Host 'Podaj adres Tailscale lub IP komputera B').Trim()
}
if ($HostB -notmatch '^[A-Za-z0-9][A-Za-z0-9.-]*$') { throw 'Nieprawidłowy adres komputera B.' }
$py = $null
$prefix = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    try {
        & py -3.12 -c 'import sys; print(sys.version)' *> (Join-Path $out 'python.log')
        if ($LASTEXITCODE -eq 0) { $py = 'py'; $prefix = @('-3.12') }
    } catch { }
}
if (-not $py) {
    $candidate = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $candidate) {
        try {
            & $candidate -c 'import sys; print(sys.version)' *> (Join-Path $out 'python.log')
            if ($LASTEXITCODE -eq 0) { $py = $candidate }
        } catch { }
    }
}
if (-not $py -and (Get-Command python -ErrorAction SilentlyContinue)) {
    try {
        & python -c 'import sys; print(sys.version)' *> (Join-Path $out 'python.log')
        if ($LASTEXITCODE -eq 0) { $py = 'python' }
    } catch { }
}
if (-not $py) {
    @(
        'Nie znaleziono działającego interpretera Python 3.12.'
        'Sprawdzono: py -3.12, projektowy .venv\Scripts\python.exe oraz python w PATH.'
        'Środowisko .venv projektu może wskazywać na niedostępny interpreter bazowy.'
        'Zainstaluj Python 3.12, utwórz .venv i zainstaluj zależności z requirements.txt.'
    ) | Set-Content -LiteralPath (Join-Path $out 'python.log') -Encoding utf8
    Stage 'Kontrole CLI i pakietu Python' 'POMINIĘTO' 'Nie znaleziono działającego Pythona; szczegóły: python.log.'
    foreach ($zip in @('Wroclaw_2025-11-24.zip','Wroclaw_2026-02-02.zip')) {
        $archive = Join-Path $PSScriptRoot ('dane\' + $zip)
        if (Test-Path -LiteralPath $archive) {
            $z = [IO.Compression.ZipFile]::OpenRead($archive)
            $names = @($z.Entries | ForEach-Object { [IO.Path]::GetFileName($_.FullName).ToLowerInvariant() })
            $z.Dispose()
            $required = @('stops.txt','routes.txt','trips.txt','stop_times.txt')
            $missing = @($required | Where-Object { $_ -notin $names })
            if ($missing.Count -eq 0 -and ('calendar.txt' -in $names -or 'calendar_dates.txt' -in $names)) {
                Stage ('Struktura archiwum GTFS ' + $zip) 'OK' 'Znaleziono wymagane pliki; parser CSV nie został uruchomiony.'
            } else { Stage ('Struktura archiwum GTFS ' + $zip) 'BŁĄD' 'Brakuje wymaganych plików.' }
        } else { Stage ('Struktura archiwum GTFS ' + $zip) 'BŁĄD' 'Nie znaleziono archiwum.' }
    }
    foreach ($n in @('Logowanie do Oracle A/B i MPK_B','Fragmentacja i wspólna migawka','Zapytanie globalne SQL','Kierunki replikacji GoldenGate','Powtarzalność próby replikacji','Panel, porównanie dwóch migawek i historia GPS','Pomiary z powtórzeniami')) {
        Stage $n 'POMINIĘTO' 'Wymagany jest działający Python z zależnościami oraz dostępne usługi Oracle.'
    }
    if (Get-Command docker -ErrorAction SilentlyContinue) {
        & docker info --format '{{.OSType}}' *> (Join-Path $out 'docker_engine.log')
        if ($LASTEXITCODE -eq 0) { Stage 'Silnik Docker' 'OK' 'Szczegóły: docker_engine.log.' }
        else { Stage 'Silnik Docker' 'BŁĄD' 'Polecenie docker jest dostępne, ale silnik nie działa; szczegóły: docker_engine.log.' }
    } else { Stage 'Silnik Docker' 'POMINIĘTO' 'Polecenia docker nie znaleziono w PATH.' }
} else {
    Stage 'Python' 'OK' 'Znaleziono działający interpreter; szczegóły: python.log.'
    & $py @prefix -m mpk --help *> (Join-Path $out 'cli_help.log')
    if ($LASTEXITCODE -eq 0) { Stage 'Składnia CLI' 'OK' 'Polecenie python -m mpk --help zakończyło się kodem 0.' }
    else { Stage 'Zależności CLI' 'BŁĄD' 'Szczegóły: cli_help.log.' }
    foreach ($zip in @('Wroclaw_2025-11-24.zip','Wroclaw_2026-02-02.zip')) {
        $archive = Join-Path $PSScriptRoot ('dane\' + $zip)
        $names = @()
        if (Test-Path -LiteralPath $archive) {
            $z = [IO.Compression.ZipFile]::OpenRead($archive)
            $names = @($z.Entries | ForEach-Object { [IO.Path]::GetFileName($_.FullName).ToLowerInvariant() })
            $z.Dispose()
            $required = @('stops.txt','routes.txt','trips.txt','stop_times.txt')
            $missing = @($required | Where-Object { $_ -notin $names })
            if ($missing.Count -eq 0 -and ('calendar.txt' -in $names -or 'calendar_dates.txt' -in $names)) {
                Stage ('GTFS ' + $zip) 'OK' 'W archiwum znaleziono wymagane pliki.'
            } else { Stage ('GTFS ' + $zip) 'BŁĄD' 'Brakuje wymaganych plików GTFS.' }
        } else { Stage ('GTFS ' + $zip) 'BŁĄD' 'Nie znaleziono archiwum.' }
    }
    if (Get-Command docker -ErrorAction SilentlyContinue) {
        & docker compose -p mpk_od_zera_a ps *> (Join-Path $out 'docker_A.log')
        Stage 'Kontener A' 'INFORMACJA' 'Szczegóły: docker_A.log; status healthy nie potwierdza działania łącza DB Link.'
        $tcp = Test-NetConnection -ComputerName $HostB -Port 1521 -WarningAction SilentlyContinue
        $tcp | Format-List * | Out-File (Join-Path $out 'tcp_B.log')
        if ($tcp.TcpTestSucceeded) { Stage 'TCP B 1521' 'OK' 'Potwierdzono wyłącznie TCP; szczegóły: tcp_B.log.' }
        else { Stage 'TCP B 1521' 'BŁĄD' 'Szczegóły: tcp_B.log; sprawdź Tailscale, zaporę i komputer B.' }
        $connectionCheck = Join-Path $out 'kontrola_polaczen.py'
        @'
import getpass
import json
import sys
from pathlib import Path
import oracledb

host_b, sql_path = sys.argv[1:3]
secret = getpass.getpass("Hasło MPK_OWNER (wspólne dla A i B): ")
def open_db(host):
    """Otwiera połączenie z Oracle na wskazanym hoście przy użyciu MPK_OWNER."""
    dsn = oracledb.makedsn(host, 1521, service_name="FREEPDB1")
    return oracledb.connect(user="mpk_owner", password=secret, dsn=dsn, tcp_connect_timeout=5)

result = {}
for label, host in (("A", "127.0.0.1"), ("B", host_b)):
    with open_db(host) as conn, conn.cursor() as cur:
        cur.execute("SELECT node_no, sha256, source_name FROM feed_info")
        result[label] = cur.fetchone()
print("DIRECT_LOGIN_A_B " + json.dumps(result, default=str, ensure_ascii=False))

with open_db("127.0.0.1") as conn, conn.cursor() as cur:
    cur.execute("SELECT COUNT(*) FROM mpk_owner.feed_info@mpk_b")
    print("MPK_B_FEED_INFO_COUNT " + str(cur.fetchone()[0]))
    cur.execute("""SELECT stop_id, service_date FROM (
                   SELECT stop_id, service_date FROM mpk_departures
                   GROUP BY stop_id, service_date
                   HAVING COUNT(DISTINCT node_no)=2
                   ORDER BY stop_id, service_date)
                   FETCH FIRST 1 ROW ONLY""")
    row = cur.fetchone()
    if row is None:
        raise RuntimeError("No stop/date served by both shards.")
    stop_id, day = row
    sql = "\n".join(line for line in Path(sql_path).read_text(encoding="utf-8").splitlines()
                    if not line.lstrip().startswith("--")).strip().rstrip(";")
    cur.execute(sql, stop_id=stop_id, service_date=day.strftime("%Y-%m-%d"))
    rows = cur.fetchall()
    print("GLOBAL_SQL_RESULT " + json.dumps({
        "stop_id": stop_id, "service_date": day.strftime("%Y-%m-%d"),
        "rows_returned": len(rows), "node_no": sorted({r[0] for r in rows}),
        "sample": rows[:10]}, default=str, ensure_ascii=False))
'@ | Set-Content -LiteralPath $connectionCheck -Encoding utf8
        & $py @prefix $connectionCheck $HostB (Join-Path $PSScriptRoot 'sql\09_przyklad_globalny.sql') *> (Join-Path $out 'polaczenia_global_sql.log')
        if ($LASTEXITCODE -eq 0) { Stage 'Logowanie A/B, MPK_B i zapytanie globalne' 'OK' 'Oczekiwano logowania FREEPDB1 na A i B, jednego rekordu przez DB Link i niepustego wyniku; szczegóły: polaczenia_global_sql.log.' }
        else { Stage 'Logowanie A/B, MPK_B lub zapytanie globalne' 'BŁĄD' 'Pierwsze nieudane połączenie lub zapytanie opisano w polaczenia_global_sql.log.' }
        & $py @prefix -m mpk verify *> (Join-Path $out 'verify.log')
        if ($LASTEXITCODE -eq 0) {
            Stage 'Logowanie A, MPK_B i fragmentacja' 'OK' 'Polecenie mpk verify zakończyło się kodem 0; szczegóły: verify.log.'
        } else { Stage 'Logowanie A, MPK_B lub fragmentacja' 'BŁĄD' 'Nieudaną kontrolę opisano w verify.log.' }
        & $py @prefix -m mpk verify-replication *> (Join-Path $out 'verify-replication.log')
        if ($LASTEXITCODE -eq 0) { Stage 'Replikacja' 'OK' 'Sprawdź, czy w logu wartości missing i extra wynoszą 0.' }
        else { Stage 'Replikacja' 'BŁĄD/POMINIĘTO' 'Pipeline może nie być skonfigurowany; sprawdź log.' }
        & $py @prefix -m mpk replication-probe --host-b $HostB *> (Join-Path $out 'replication-probe.log')
        if ($LASTEXITCODE -eq 0) { Stage 'Próba replikacji' 'OK' 'Szczegóły operacji INSERT/UPDATE/DELETE znajdują się w logu.' }
        else { Stage 'Próba replikacji' 'BŁĄD/POMINIĘTO' 'Szczegóły: replication-probe.log.' }
        $before = Get-ChildItem (Join-Path $PSScriptRoot 'wyniki') -Directory -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        & $py @prefix -m mpk experiment --host-b $HostB *> (Join-Path $out 'experiment.log')
        if ($LASTEXITCODE -eq 0) {
            $after = Get-ChildItem (Join-Path $PSScriptRoot 'wyniki') -Directory |
                Sort-Object LastWriteTime -Descending | Select-Object -First 1
            if ($after -and (!$before -or $after.FullName -ne $before.FullName)) {
                Copy-Item -LiteralPath $after.FullName -Destination (Join-Path $out 'pomiar') -Recurse
            }
            Stage 'Pomiary' 'OK' 'Pomiary zakończono; nowe surowe wyniki skopiowano do katalogu pomiar. Szczegóły: experiment.log.'
        } else { Stage 'Pomiary' 'BŁĄD/POMINIĘTO' 'Szczegóły: experiment.log.' }
        try {
            $r = Invoke-WebRequest 'http://127.0.0.1:8501/' -TimeoutSec 10
            Stage 'Panel HTTP' 'OK' ('Kod HTTP: ' + [int]$r.StatusCode)
            & $py @prefix (Join-Path $PSScriptRoot 'test_panel.py') *> (Join-Path $out 'test_panel.log')
            if ($LASTEXITCODE -eq 0) { Stage 'Test panelu' 'OK' 'Szczegóły: test_panel.log.' }
            else { Stage 'Test panelu' 'BŁĄD' 'Szczegóły: test_panel.log.' }
        } catch { Stage 'Panel' 'POMINIĘTO' 'Uruchom python -m mpk web i ponów kontrolę.' }
        Stage 'Zapytanie globalne SQL' 'RĘCZNIE' 'Uruchom sql\09_przyklad_globalny.sql w SQL Developer jako MPK_OWNER na A i zapisz wynik w tym katalogu.'
        Stage 'Historia w panelu' 'RĘCZNIE' 'Otwórz /historia, porównaj dwie zaimportowane migawki i zapisz obserwację w tym katalogu.'
    } else {
        Stage 'Kontrole Docker i baz danych' 'POMINIĘTO' 'Polecenie docker jest niedostępne.'
    }
}
@'
Odtwarzanie po awarii B (ręcznie; nie usuwaj wolumenów)
1. Najpierw pomyślnie wykonaj verify-replication i replication-probe.
2. Na B uruchom: docker compose -p mpk_od_zera_b stop. Nie używaj down ani down -v.
3. Na A odśwież /wezly i /; zapisz dokładny komunikat w awaria_B_obserwacje.txt.
4. Na B uruchom: docker compose -p mpk_od_zera_b up -d --wait.
5. Na A sprawdź Test-NetConnection <B> -Port 1521. W GoldenGate potwierdź,
   że istniejące pipeline'y wróciły do stanu Running, a opóźnienie maleje. Nie powtarzaj ładowania początkowego.
6. Po wyzerowaniu opóźnienia uruchom ponownie ten skrypt. Potwierdź poprawną próbę
   oraz missing=0 i extra=0 dla każdej tabeli i kierunku w verify-replication.log.
'@ | Set-Content -LiteralPath (Join-Path $out 'awaria_B_kroki.txt') -Encoding utf8
Stage 'Zakończenie' 'GOTOWE' $out
Write-Host ('Zachowaj cały katalog z wynikami: ' + $out)
