# Audyt i plan replikacji MPK Wrocław

Autorzy projektu: Julia Budziszewska i Stanisław Krupa.

## Wymagania i status

W repozytorium nie ma osobnego oficjalnego pliku z wymaganiami prowadzącego.
Zakres audytu pochodzi z polecenia projektowego oraz [sprawozdania](./main.tex).

| Wymaganie | Miejsce realizacji | Status |
|---|---|---|
| Model obiektowo-relacyjny | `sql/01_model.sql`, `sql/02_odjazdy_lokalne.sql`, `mpk/web.py` | Spełnione w zakresie widoku obiektowego `MPK_STOP_OBJECTS`; nie jest to baza czysto obiektowa |
| Fragmentacja GTFS | `mpk/feed.py:node_for`, `mpk/oracle.py:load_shard`, `sql/03_widoki.sql` | Niezweryfikowane na dwóch bazach |
| Ciągła replikacja danych | `compose.goldengate.yaml`, `sql/08_replica_schema.sql`, provisioning `mpk/oracle.py`, pipeline'y GoldenGate z instrukcji A | Niezweryfikowane; pipeline'y trzeba utworzyć i uruchomić w GoldenGate Free na A |
| Porównanie i wykrywanie różnic replik | `mpk verify-replication`, `mpk/oracle.py:verify_replication` | Niezweryfikowane bez Oracle A/B |
| Zapytania globalne | `sql/03_widoki.sql`, `sql/07_weryfikacja.sql`, `mpk/oracle.py:verify` | Niezweryfikowane na A/B |
| Przystanki o tej samej nazwie | `mpk/web.py:departures` | Poprawione przez odrębne wyniki z `stop_id` i współrzędnymi; runtime niezweryfikowany |
| Pojazdy, historia, raporty i XLSX | `mpk/vehicles.py`, `mpk/history.py`, `mpk/explore.py`, `mpk/reporting.py` | Kod obecny; runtime niezweryfikowany |
| Instrukcje hostów | `instrukcja_komputer_A.txt`, `instrukcja_komputer_B.txt` | Poprawione; fizyczne wykonanie niezweryfikowane |
| Sekrety | `.gitignore`, `.env.example`, lokalny `.env` | `.env` przeniesiony poza folder projektu; nie dołączać do paczki |

## Fragmentacja — odrębna od replikacji

- A jest właścicielem GTFS fragmentu 0; B jest właścicielem fragmentu 1.
- Kryterium: `CRC32(UTF-8(route_id)) % 2`; wynik 0 → A, wynik 1 → B.
  `TRIPS` dziedziczy lokalizację linii (`route_id`), a `STOP_TIMES`
  lokalizację kursu (`trip_id`). Właścicielskie `ROUTES`, `TRIPS` i
  `STOP_TIMES` są rozłączne.
- `MPK_ROUTES`, `MPK_DEPARTURES` i `MPK_HISTORY` na A składają dane
  właścicielskie z obu baz przez Oracle DB Link `MPK_B` i `UNION ALL`.
  Jeżeli B jest niedostępny, odczyt globalny przez DB Link może nie działać.
- Import GTFS zapisuje snapshoty źródłowe. `sql/04_replikacja.sql` nadal
  kopiuje słowniki na potrzeby importu, ale nie jest nazywane replikacją CDC.

## Replikacja ciągła — implementacja i zakres

Używany jest **Oracle GoldenGate Free 23.3** jako osobny kontener tylko na A.
Oracle dokumentuje wsparcie GoldenGate Free dla Oracle Database 23ai Free,
ciągły cykl pipeline (Extract/Replicat), initial load i limit 20 GB na bazę:
[wymagania i instalacja](https://docs.oracle.com/en/middleware/goldengate/free/23/uggfe/get-started-goldengate-free.html),
[połączenia do Oracle](https://docs.oracle.com/en/middleware/goldengate/free/23/uggfe/create-database-connections.html),
[pipeline'y i konfiguracja](https://docs.oracle.com/en/middleware/goldengate/free/23/uggfe/create-pipelines.html).
Wymagana jest akceptacja licencji obrazu w Oracle Container Registry.

`mpk init` przygotowuje odbiorcze schematy z pustymi tabelami o kluczach:
`MPK_REPLICA_A` na B i `MPK_REPLICA_B` na A. Są osobne od schematów
właścicielskich; nie mogą być użyte jako źródła aplikacji ani importera.
`compose.goldengate.yaml` uruchamia GoldenGate Free i zapisuje jego stan w
trwałych wolumenach.

Na A należy utworzyć i uruchomić dwa pipeline'y **One-way Database
Replication** z `instrukcja_komputer_A.txt`:

| Pipeline | Źródło (właściciel) | Odbiorca (replika) |
|---|---|---|
| `MPK_A_DO_B` | `MPK_OWNER` na A | `MPK_REPLICA_A` na B |
| `MPK_B_DO_A` | `MPK_OWNER` na B | `MPK_REPLICA_B` na A |

Każdy obejmuje 11 tabel: `FEED_INFO`, `STOPS`, `SERVICE_DAYS`, `ROUTES`,
`TRIPS`, `STOP_TIMES`, `EXPECTED_COUNTS`, `ROUTE_HISTORY`,
`HISTORY_VERSIONS`, `MPK_VEHICLE_POS`, `MPK_TX_PROBE`. Initial load replikuje
zastane dane; późniejszy capture/apply przenosi zatwierdzone inserty, update'y
i delete'y z redo. Replikacja jest asynchroniczna, więc po zapisie może
wystąpić lag.

**Konflikty i duplikaty:** pipeline'y mają stałe kierunki i odrębne schematy
odbiorcze. Zmiany w `MPK_REPLICA_A/B` są zabronione; Extract czyta tylko
`MPK_OWNER`, zatem apply nie tworzy pętli. Klucze główne istnieją w źródłach
i tabelach docelowych; GoldenGate używa checkpointów przy ponawianiu.
Właścicielskie fragmenty nigdy nie są nadpisywane przez kopie.

**Awaria i odzyskiwanie:** awaria DB Link blokuje wspólne zapytania aplikacji.
GoldenGate przechowuje checkpointy/trails na wolumenie. Po powrocie obu baz
i sieci pipeline powinien odtworzyć zaległości; jeśli jego status jest
Stopped, uruchom istniejący pipeline w konsoli. Nie kasuj wolumenów i nie
uruchamiaj ponownie initial load na zapełnionych replikach. Potwierdź
`Running`, lag bliski zera i uruchom `python -m mpk verify-replication`.

## Polecenia weryfikacyjne

Po utworzeniu i uruchomieniu obu pipeline'ów na A:

```powershell
& .\.venv\Scripts\python.exe -m mpk verify
& .\.venv\Scripts\python.exe -m mpk verify-replication
& .\.venv\Scripts\python.exe -m mpk replication-probe --host-b $b
```

Pierwsze sprawdza fragmentację oraz bazowe DB Link. Drugie dla każdej z 11
tabel porównuje źródło z odpowiednią repliką w obu kierunkach, wypisując
liczności i różnice `MINUS`. Wymagane `missing=0, extra=0`. SQL do kontroli
samych fragmentów i kopii importowych jest w `sql/07_weryfikacja.sql`.
`replication-probe` używa tylko tabeli technicznej `MPK_TX_PROBE`: wstawia
UUID do obu właścicieli, czeka na oba lustra, aktualizuje klucz główny,
sprawdza UPDATE, usuwa swoje wiersze i czeka na DELETE po obu stronach.
Po utracie łączności przywróć Tailscale/Oracle, upewnij się w konsoli, że
oba pipeline'y znów są `Running` (wznowienie istniejącego pipeline'u, bez
ponownego initial load), poczekaj aż lag spadnie, a następnie ponów probe
i pełne `verify-replication`; te polecenia wykrywają rozbieżności, natomiast
samą synchronizację wykonują Extract/Replicat GoldenGate.

## Zmiany oraz ograniczenia wykonanej kontroli

- Dodano ciągłą technologię i odbiorcze schematy do Compose/provisioningu,
  stały zestaw tabel replikowanych, CLI do porównania w obie strony i
  instrukcję konfiguracji Oracle GoldenGate Free. Import jest nadal
  oddzielnym procesem ładowania snapshotów.
- Instrukcje A/B wyjaśniają węzły, kierunki pipeline'ów, outage/catch-up,
  weryfikację, Oracle Registry i sekret lokalny.
- Testy dwóch komputerów, startów Oracle/GoldenGate, pipeline'ów, initial
  load, opóźnienia i catch-up nie zostały wykonane. `docker` nie jest
  dostępny w PATH; `.venv` wskazuje na brakujący interpreter Python 3.12.
  Narzędzie środowiskowe wyświetla pakiety, ale nie naprawiło interpretera.
  Nie deklarujemy, że replikacja działa — dopóki na A nie powstaną oba
  pipeline'y i `verify-replication` nie zakończy się różnicami zerowymi,
  status pozostaje **niezweryfikowany**.
- Wcześniejsze pliki pod `wyniki/` i liczby w sprawozdaniu są historyczne,
  nie są pomiarami z tego audytu. Pola `\wpisz{...}` pozostają szablonem.
- `.env` przeniesiono bez zmiany zawartości poza projekt do
  `C:\Users\Lenovo\Desktop\mpk_zatrudnijcie_mnie\MPK-local-secrets\.env`.
  Przy istniejącym wolumenie odtwórz jego własny `.env`; nigdy nie kopiuj
  go między hostami ani do paczki.
