"""Pomiary wydajności odczytów, zapytań rozproszonych i replikacji."""
import csv
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median, pstdev
from time import perf_counter
from uuid import uuid4
from .oracle import connect, password, validate_remote
from .web import table

SOURCE = {"A": "stops", "B": "mpk_owner.stops@mpk_b"}
WARMUPS = 2
REPETITIONS = 10


def benchmark(cur):
    """Mierzy odczyty lokalne, zdalne i rozproszone oraz sprawdza ich wyniki."""
    results, raw = [], []
    for limit in (10, 100, 1000):
        samples = {"A": [], "B": []}
        reference = None
        for trial in range(WARMUPS + REPETITIONS):
            for node in (("A","B") if trial % 2 == 0 else ("B","A")):
                start = perf_counter()
                cur.execute(f"SELECT stop_id,stop_name FROM {SOURCE[node]} ORDER BY stop_id FETCH FIRST {limit} ROWS ONLY")
                records = cur.fetchall()
                elapsed = (perf_counter()-start)*1000
                if node == "A" and reference is None:
                    reference = records
                if records != reference:
                    raise RuntimeError("Odczyty z kopii A i B zwróciły różne rekordy.")
                is_warmup = trial < WARMUPS
                raw.append(("TOP_N", node, limit, trial + 1, int(is_warmup), len(records), round(elapsed, 3)))
                if not is_warmup:
                    samples[node].append(elapsed)
        for node, times in samples.items():
            results.append(("TOP_N", node, limit, len(reference), len(times), round(median(times), 3), round(mean(times), 3), round(min(times), 3), round(max(times), 3), round(pstdev(times), 3)))

    # Zliczanie całej tabeli stanowi inny wzorzec dostępu niż pobieranie pierwszych N wierszy.
    totals = {}
    for trial in range(WARMUPS + REPETITIONS):
        for node in (("A", "B") if trial % 2 == 0 else ("B", "A")):
            start = perf_counter()
            cur.execute(f"SELECT COUNT(*) FROM {SOURCE[node]}")
            count = cur.fetchone()[0]
            elapsed = (perf_counter() - start) * 1000
            if node in totals and count != totals[node]:
                raise RuntimeError(f"Liczba przystanków na węźle {node} zmieniła się w trakcie pomiaru.")
            totals[node] = count
            raw.append(("COUNT_ALL", node, "all", trial + 1, int(trial < WARMUPS), count, round(elapsed, 3)))
    counts = {}
    for row in raw:
        if row[0] == "COUNT_ALL" and row[4] == 0:
            counts.setdefault(row[1], []).append(row[6])
    if totals.get("A") != totals.get("B"):
        raise RuntimeError("Liczba przystanków na kopiach A i B jest różna.")
    for node, times in counts.items():
        results.append(("COUNT_ALL", node, "all", totals[node], len(times), round(median(times), 3), round(mean(times), 3), round(min(times), 3), round(max(times), 3), round(pstdev(times), 3)))

    # Skan większej tabeli ogranicza wpływ stałego opóźnienia sieciowego,
    # które dominuje przy niewielkiej, replikowanej tabeli STOPS.
    cur.execute("SELECT total_rows FROM expected_counts WHERE table_name='stop_times'")
    expected_row = cur.fetchone()
    if expected_row is None:
        raise RuntimeError("Brak oczekiwanej liczby rekordów STOP_TIMES.")
    expected_fragment_total = expected_row[0]
    fragment_counts = {}
    fragment_times = {node: [] for node in SOURCE}
    for trial in range(WARMUPS + REPETITIONS):
        for node in (("A", "B") if trial % 2 == 0 else ("B", "A")):
            start = perf_counter()
            cur.execute(f"SELECT COUNT(*) FROM {'stop_times' if node == 'A' else 'mpk_owner.stop_times@mpk_b'}")
            count = cur.fetchone()[0]
            elapsed = (perf_counter() - start) * 1000
            if node in fragment_counts and count != fragment_counts[node]:
                raise RuntimeError(f"Liczba rekordów STOP_TIMES na węźle {node} zmieniła się w trakcie pomiaru.")
            fragment_counts[node] = count
            is_warmup = trial < WARMUPS
            raw.append(("COUNT_STOP_TIMES", node, "all", trial + 1, int(is_warmup), count, round(elapsed, 3)))
            if not is_warmup:
                fragment_times[node].append(elapsed)
    if fragment_counts["A"] + fragment_counts["B"] != expected_fragment_total:
        raise RuntimeError("Liczebność fragmentów STOP_TIMES zmieniła się w trakcie pomiaru.")
    for node, times in fragment_times.items():
        results.append(("COUNT_STOP_TIMES", node, "all", fragment_counts[node], len(times), round(median(times), 3), round(mean(times), 3), round(min(times), 3), round(max(times), 3), round(pstdev(times), 3)))

    # Mierzy widok rozproszony używany na głównym ekranie odjazdów
    # i porównuje wynik z jawnym połączeniem obu lokalnych fragmentów.
    cur.execute("""SELECT service_date FROM service_days
                   ORDER BY ABS(service_date-TRUNC(SYSDATE)), service_date
                   FETCH FIRST 1 ROW ONLY""")
    day_row = cur.fetchone()
    if day_row is None:
        raise RuntimeError("Brak dni obsługi do pomiaru zapytania rozproszonego.")
    day = day_row[0]
    cur.execute("""SELECT stop_id FROM mpk_departures WHERE service_date=:day
                   GROUP BY stop_id HAVING COUNT(DISTINCT node_no)=2
                   ORDER BY stop_id FETCH FIRST 1 ROW ONLY""", day=day)
    stop_row = cur.fetchone()
    if stop_row is None:
        raise RuntimeError("Nie znaleziono przystanku obsługiwanego przez linie z obu węzłów.")
    stop_id = stop_row[0]
    fields = "departure_seconds, route_short_name, route_id, trip_headsign, route_type, node_no, trip_id, stop_sequence"
    cur.execute(f"""SELECT {fields} FROM (
                   SELECT departure_seconds,route_short_name,route_id,trip_headsign,route_type,0 AS node_no,trip_id,stop_sequence
                   FROM local_departures WHERE stop_id=:stop_id AND service_date=:day
                   UNION ALL
                   SELECT departure_seconds,route_short_name,route_id,trip_headsign,route_type,1 AS node_no,trip_id,stop_sequence
                   FROM mpk_owner.local_departures@mpk_b WHERE stop_id=:stop_id AND service_date=:day
                   ) ORDER BY departure_seconds,trip_id,stop_sequence FETCH FIRST 200 ROWS ONLY""",
                stop_id=stop_id, day=day)
    expected = cur.fetchall()
    if not expected:
        raise RuntimeError("Wybrany przystanek nie ma odjazdów do pomiaru.")
    samples = []
    for trial in range(WARMUPS + REPETITIONS):
        start = perf_counter()
        cur.execute(f"""SELECT {fields} FROM mpk_departures
                       WHERE stop_id=:stop_id AND service_date=:day
                       ORDER BY departure_seconds,trip_id,stop_sequence FETCH FIRST 200 ROWS ONLY""",
                    stop_id=stop_id, day=day)
        actual = cur.fetchall()
        elapsed = (perf_counter() - start) * 1000
        if actual != expected:
            raise RuntimeError("Widok MPK_DEPARTURES zwrócił inny wynik niż jawne scalenie fragmentów.")
        is_warmup = trial < WARMUPS
        raw.append(("DISTRIBUTED_DEPARTURES", "A→B", f"{stop_id} / {day:%Y-%m-%d}", trial + 1, int(is_warmup), len(actual), round(elapsed, 3)))
        if not is_warmup:
            samples.append(elapsed)
    results.append(("DISTRIBUTED_DEPARTURES", "A→B", f"{stop_id} / {day:%Y-%m-%d}", len(expected), len(samples), round(median(samples), 3), round(mean(samples), 3), round(min(samples), 3), round(max(samples), 3), round(pstdev(samples), 3)))
    return results, raw


HEAD = ("Test", "Węzeł", "Limit", "Wiersze", "Liczba prób", "Mediana [ms]", "Średnia [ms]", "Min [ms]", "Max [ms]", "Odchylenie standardowe [ms]")
RAW_HEAD = ("Test", "Węzeł", "Limit", "Próba", "Rozgrzewka", "Wiersze", "Czas [ms]")


def cluster(cur, params, snapshot):
    """Prezentuje stan węzłów i fragmentów oraz opcjonalnie uruchamia pomiary."""
    counts = []
    for name in ("routes","trips","stop_times"):
        cur.execute(f"SELECT (SELECT COUNT(*) FROM {name}), (SELECT COUNT(*) FROM mpk_owner.{name}@mpk_b),total_rows FROM expected_counts WHERE table_name=:1",[name])
        a,b,expected=cur.fetchone()
        counts.append((name,a,b,a+b,expected,"zgodne" if a+b==expected else "rozbieżność"))
    body = "<h2>Węzły Oracle</h2>"+table(("Węzeł","Archiwum","SHA-256"),[("AB"[i],name,sha) for i,sha,name in snapshot])
    body += "<h3>Fragmentacja</h3>"+table(("Tabela","A","B","A + B","GTFS","Suma kontrolna liczebności"),counts)
    body += '<h3>Pomiary dostępu i zapytania rozproszonego</h3><p>Porównanie kopii A/B (pobranie 10/100/1000 wierszy i zliczenie STOPS), zliczenie dużej tabeli STOP_TIMES na obu fragmentach oraz pomiar widoku odjazdów MPK_DEPARTURES z kontrolą wyniku względem jawnego scalenia obu fragmentów. Dwie rozgrzewki i 10 mierzonych prób w każdym wariancie.</p><form><button name="measure" value="1">Wykonaj pomiar</button></form>'
    if params.get("measure")==["1"]:
        summary, _ = benchmark(cur)
        body += table(HEAD,summary)
    return body


def prepare_probe(conn, remote):
    """Przygotowuje tabelę techniczną do kontrolowanej próby transakcyjnej."""
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM user_tables WHERE table_name='MPK_TX_PROBE'")
        if not cur.fetchone()[0]:
            cur.execute("CREATE TABLE mpk_tx_probe (run_id VARCHAR2(32) PRIMARY KEY)")
        if remote:
            cur.execute("GRANT SELECT, INSERT, DELETE ON mpk_tx_probe TO mpk_link_reader")


def experiment(host):
    """Wykonuje pomiary A/B, kontrolę transakcji i zapisuje wyniki przebiegu."""
    validate_remote(host)
    secret = password("Hasło MPK_OWNER: ")
    with connect(host,"mpk_owner",secret) as b, connect("127.0.0.1","mpk_owner",secret) as a:
        with a.cursor() as cur:
            from .oracle import check_snapshot
            cur.execute("SET TRANSACTION READ ONLY")
            nodes = check_snapshot(cur)
            with b.cursor() as remote:
                remote.execute("SELECT sys_context('USERENV','DB_UNIQUE_NAME'),sha256 FROM feed_info WHERE node_no=1")
                if not remote.fetchone():
                    raise RuntimeError("Podany serwer nie jest węzłem B.")
            results, raw = benchmark(cur)
            a.rollback()
        prepare_probe(b,True)
        prepare_probe(a,False)
        key=uuid4().hex
        tables=("mpk_tx_probe","mpk_owner.mpk_tx_probe@mpk_b")
        checks=[]
        with a.cursor() as cur:
            try:
                for commit in (False,True):
                    for name in tables:
                        cur.execute(f"INSERT INTO {name} (run_id) VALUES (:1)",[key])
                    if commit:
                        a.commit()
                    else:
                        a.rollback()
                    for n,name in enumerate(tables):
                        cur.execute(f"SELECT COUNT(*) FROM {name} WHERE run_id=:1",[key])
                        actual=cur.fetchone()[0]
                        checks.append(("COMMIT" if commit else "ROLLBACK","AB"[n],int(commit),actual))
                        if actual != int(commit):
                            raise RuntimeError("Wynik próby transakcji niezgodny z oczekiwanym.")
            finally:
                a.rollback()
                for name in tables:
                    cur.execute(f"DELETE FROM {name} WHERE run_id=:1",[key])
                a.commit()
        replica = []
        with a.cursor() as cur:
            cur.execute("SELECT stop_id,stop_name FROM stops ORDER BY stop_id FETCH FIRST 1 ROW ONLY")
            stop_id, _ = cur.fetchone()
            def compare(stage, expected):
                """Porównuje stan kopii przystanku z oczekiwaną liczbą różnic."""
                cur.execute("""SELECT COUNT(*) FROM stops a JOIN mpk_owner.stops@mpk_b b
                    ON a.stop_id=b.stop_id WHERE a.stop_id=:id AND a.stop_name<>b.stop_name""",id=stop_id)
                value = cur.fetchone()[0]
                replica.append((stage,stop_id,expected,value))
                if value != expected:
                    raise RuntimeError("Niezgodny wynik porównania słownika przystanków.")
            try:
                compare("Stan początkowy",0)
                cur.execute("UPDATE stops SET stop_name=:test WHERE stop_id=:id",test="TEST_"+key,id=stop_id)
                compare("Niezatwierdzona zmiana lokalnej kopii",1)
                cur.execute("""UPDATE stops SET stop_name=(SELECT stop_name FROM mpk_owner.stops@mpk_b
                               WHERE stop_id=:id) WHERE stop_id=:id""",id=stop_id)
                compare("Synchronizacja rekordu z B",0)
            finally:
                a.rollback()
            compare("Po wycofaniu próby",0)
        out=Path("wyniki")/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        out.mkdir(parents=True)
        for filename,head,records in (("wydajnosc_podsumowanie.csv",HEAD,results),("wydajnosc_surowe.csv",RAW_HEAD,raw),("transakcje.csv",("Operacja","Węzeł","Oczekiwane","Zmierzono"),checks),("replikacja.csv",("Etap","ID przystanku","Oczekiwane różnice","Zmierzono"),replica)):
            with (out/filename).open("w",encoding="utf-8-sig",newline="") as stream:
                writer=csv.writer(stream,delimiter=";")
                writer.writerow(head)
                writer.writerows(records)
        (out/"metodyka.txt").write_text(
            f"Uruchomienie UTC: {datetime.now(timezone.utc).isoformat(timespec='seconds')}\n"
            f"Adres węzła B: {host}\n"
            f"Migawka A/B: {nodes[0][1]}\nŹródło danych: {nodes[0][2]}\n"
            "Zakres: odczyt replikowanej tabeli STOPS na A lokalnie i na B przez database link MPK_B oraz zapytanie widoku odjazdów MPK_DEPARTURES.\n"
            "Test TOP_N pobiera uporządkowane pierwsze 10, 100 lub 1000 wierszy; COUNT_ALL zlicza całą tabelę; DISTRIBUTED_DEPARTURES mierzy do 200 odjazdów z przystanku wspólnego dla obu fragmentów.\n"
            f"Na każdy wariant przypada {WARMUPS} rozgrzewka i {REPETITIONS} mierzonych prób; kolejność A/B jest przeplatana.\n"
            "Czas obejmuje wykonanie zapytania i pobranie wyniku przez klienta. CSV wydajnosc_surowe.csv zachowuje każdą próbę; wydajnosc_podsumowanie.csv podaje medianę, średnią, minimum, maksimum i odchylenie standardowe.\n"
            "Pliki transakcje.csv i replikacja.csv są kontrolami poprawności, nie pomiarami szybkości ani skalowalności.\n",
            encoding="utf-8")
        with a.cursor() as cur, (out/"plany.txt").open("w",encoding="utf8") as stream:
            for node,source in SOURCE.items():
                ident="M"+uuid4().hex[:20]
                try:
                    cur.execute(f"EXPLAIN PLAN SET STATEMENT_ID='{ident}' FOR SELECT stop_id,stop_name FROM {source} ORDER BY stop_id FETCH FIRST 100 ROWS ONLY")
                    cur.execute("SELECT plan_table_output FROM TABLE(dbms_xplan.display('PLAN_TABLE',:id,'BASIC +REMOTE'))",id=ident)
                    stream.write(node+"\n"+"\n".join(r[0] for r in cur)+"\n")
                except Exception as error:
                    stream.write(f"{node}: plan niedostępny: {error}\n")
                finally:
                    a.rollback()
        from .reporting import create_workbook
        workbook = create_workbook(out)
        print(f"Wyniki prób, skoroszyt Excel i plany: {out.resolve()}")
