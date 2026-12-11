# MPK Wrocław — rozproszona baza danych

Projekt demonstracyjny dla przedmiotu „Rozproszone i obiektowe bazy danych”. System łączy dwie niezależne instancje Oracle Database Free, dzieli dane GTFS między węzły, udostępnia zapytania globalne i lokalny panel WWW.

> **Stan:** kod, skrypty i instrukcje są przygotowane, ale uruchomienia na dwóch komputerach, testów Oracle/GoldenGate oraz pomiarów nie potwierdzono. Szczegółowa lista kryteriów i statusów znajduje się w [WYMAGANIA_I_STATUS.txt](WYMAGANIA_I_STATUS.txt). Nie traktuj historycznych plików w `wyniki/` jako wyników bieżącego testu.

## Architektura w skrócie

- **Komputer A:** aplikacja, Oracle A i właścicielski fragment 0.
- **Komputer B:** niezależny Oracle B i właścicielski fragment 1.
- A odczytuje B przez Oracle Database Link `MPK_B`.
- Przydział `ROUTES` jest deterministyczny: `CRC32(UTF-8(route_id)) % 2`; kursy i czasy odjazdów podążają za trasą.
- GoldenGate jest osobnym, ręcznie konfigurowanym rozszerzeniem CDC — sam plik Compose nie oznacza, że replikacja działa.
- Panel uruchamia się lokalnie na A pod `http://127.0.0.1:8501`.

## Wymagania

- Windows 10/11 x64 na A i B.
- Docker Desktop z działającym silnikiem kontenerów Linux na obu komputerach.
- Python 3.12 na A.
- Tailscale na obu komputerach, zalogowany do tej samej prywatnej sieci.
- Dostęp do obrazu Oracle Database Free z Oracle Container Registry.

Szczegółowe instrukcje dla komputerów A i B są w [instalacja_od_zera.txt](instalacja_od_zera.txt), [instrukcja_komputer_A.txt](instrukcja_komputer_A.txt) i [instrukcja_komputer_B.txt](instrukcja_komputer_B.txt). Instrukcja B pozwala uruchomić samą bazę bez klonowania repozytorium.

## Pierwsze uruchomienie

1. Skonfiguruj Tailscale i Docker Desktop na A oraz B.
2. Na B uruchom Oracle zgodnie z instrukcją komputera B. Zachowaj lokalny plik `.env` i wolumen bazy na tym komputerze.
3. Na A sklonuj repozytorium, zainstaluj Python 3.12, a następnie w PowerShell, w katalogu projektu:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start.ps1 -Rola A
   ```

4. Zainicjuj połączenie z B i zaimportuj dostarczone migawki GTFS (zastąp `<adres-B>` adresem Tailscale komputera B):

   ```powershell
   $b = '<adres-B>'
   Test-NetConnection -ComputerName $b -Port 1521
   .\.venv\Scripts\python.exe -m mpk init --host-b $b
   .\.venv\Scripts\python.exe -m mpk import --host-b $b .\dane\Wroclaw_2025-11-24.zip .\dane\Wroclaw_2026-02-02.zip
   .\.venv\Scripts\python.exe -m mpk verify
   ```

5. Uruchom panel:

   ```powershell
   .\.venv\Scripts\python.exe -m mpk web
   ```

   Otwórz `http://127.0.0.1:8501`. Test panelu wymaga uruchomionej aplikacji i przygotowanej bazy:

   ```powershell
   .\.venv\Scripts\python.exe .\test_panel.py
   ```

## Weryfikacja i raportowanie

- `python -m mpk --help` — dostępne polecenia CLI.
- `python -m mpk verify` — fragmentacja, wspólna migawka i spójność między węzłami; wymaga działających baz A/B.
- `python -m mpk verify-replication` oraz `python -m mpk replication-probe --host-b <adres-B>` — kontrola GoldenGate po ręcznym skonfigurowaniu obu pipeline'ów.
- `python -m mpk experiment --host-b <adres-B>` — pomiary na działającym środowisku A/B; zapisuje nowy katalog w `wyniki/`.
- [raport/main.tex](raport/main.tex) — źródło raportu; kompilacja wymaga instalacji LaTeX.

Skrypt [uruchom_testy.ps1](uruchom_testy.ps1) zbiera kontrole dostępności środowiska i testy możliwe do wykonania. Wynik „SKIPPED” oznacza, że test nie został wykonany, a nie że zakończył się pomyślnie.

## Bezpieczeństwo i dane lokalne

- Nigdy nie commituj `.env`, haseł, danych logowania, adresów lub konfiguracji specyficznych dla hosta. `.env.example` jest wyłącznie szablonem.
- Nie kopiuj pliku `.env` ani wolumenu Oracle z A na B. Każdy komputer ma własne sekrety i konfigurację.
- `.venv/`, lokalne logi oraz katalogi `wyniki/testy_*/` są wykluczone przez `.gitignore`.
- Dostarczone archiwa GTFS w `dane/` są wejściowymi migawkami danych projektu; nie wpisuj do raportu wyników, których nie uzyskano z rzeczywistego uruchomienia.

## Autorzy

Julia Budziszewska i Stanisław Krupa.
