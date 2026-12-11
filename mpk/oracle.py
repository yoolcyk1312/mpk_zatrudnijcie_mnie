"""Konfiguracja dwóch węzłów i ładowanie migawki GTFS."""

import getpass
import hashlib
import re
import time
import uuid
from collections import Counter
from ipaddress import ip_address
from pathlib import Path
from zipfile import ZipFile

import oracledb

from . import feed
from .gtfs import validate_archive

ROOT = Path(__file__).resolve().parent.parent
TABLES = ("routes", "trips", "stop_times")
REMOTE_OBJECTS = ("feed_info", "stops", "service_days", "routes", "trips",
                  "stop_times", "local_departures", "route_history", "history_versions",
                  "mpk_vehicle_pos", "mpk_tx_probe")
REPLICATED_TABLES = ("feed_info", "stops", "service_days", "routes", "trips",
                     "stop_times", "expected_counts", "route_history",
                     "history_versions", "mpk_vehicle_pos", "mpk_tx_probe")


def password(prompt):
    """Pobiera hasło w sposób niejawny i sprawdza jego dopuszczalny format."""
    value = getpass.getpass(prompt)
    if not re.fullmatch(r"[A-Za-z0-9_#!@%+-]{12,30}", value):
        raise ValueError("Hasło projektu: 12–30 znaków, dozwolone A–Z a–z 0–9 _#!@%+-")
    return value


def dsn(host):
    """Buduje deskryptor połączenia Oracle dla usługi FREEPDB1."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", host):
        raise ValueError("Podaj adres IPv4 lub nazwę hosta bez portu")
    return oracledb.makedsn(host, 1521, service_name="FREEPDB1")


def connect(host, user, secret):
    """Otwiera połączenie z Oracle z limitem czasu na zestawienie TCP."""
    return oracledb.connect(user=user, password=secret, dsn=dsn(host),
                            tcp_connect_timeout=5)


def sql_file(cursor, name, **values):
    """Wykonuje polecenia z pliku SQL po uzupełnieniu wskazanych wartości."""
    source = (ROOT / "sql" / name).read_text(encoding="utf-8")
    source = "\n".join(line for line in source.splitlines()
                       if not line.lstrip().startswith("--"))
    for statement in source.strip().split(";"):
        if statement.strip():
            cursor.execute(statement.format(**values))


def create_user(cur, user, secret):
    """Tworzy brakowego użytkownika Oracle i nadaje mu prawo logowania."""
    cur.execute("SELECT COUNT(*) FROM dba_users WHERE username = :1", [user.upper()])
    if not cur.fetchone()[0]:
        cur.execute(f'CREATE USER {user} IDENTIFIED BY "{secret}"')
    # Ponowna konfiguracja nie zmienia automatycznie istniejącego hasła.
    cur.execute(f"GRANT CREATE SESSION TO {user}")


def provision(host, is_a, owner_password, reader_password):
    """Konfiguruje schemat właścicielski i odbiorczy na wskazanym węźle."""
    replica_user = "mpk_replica_b" if is_a else "mpk_replica_a"
    admin = getpass.getpass(f"Hasło SYSTEM na {host}: ")
    with connect(host, "system", admin) as conn, conn.cursor() as cur:
        create_user(cur, "mpk_owner", owner_password)
        cur.execute("ALTER USER mpk_owner QUOTA UNLIMITED ON users")
        cur.execute("GRANT CREATE TABLE, CREATE VIEW, CREATE TYPE TO mpk_owner")
        create_user(cur, replica_user, owner_password)
        cur.execute(f"ALTER USER {replica_user} QUOTA UNLIMITED ON users")
        cur.execute(f"GRANT CREATE TABLE, CREATE VIEW TO {replica_user}")
        if is_a:
            cur.execute("GRANT CREATE DATABASE LINK TO mpk_owner")
        else:
            create_user(cur, "mpk_link_reader", reader_password)
    with connect(host, "mpk_owner", owner_password) as conn, conn.cursor() as cur:
        # Oracle zatwierdza DDL osobno. Sprawdzamy każdy obiekt na wypadek
        # przerwania pierwszego uruchomienia w połowie instalacji.
        for statement in (ROOT / "sql" / "01_model.sql").read_text(encoding="utf-8").split(";"):
            if not statement.strip():
                continue
            _, kind, name, *_ = statement.split()
            cur.execute("SELECT COUNT(*) FROM user_objects WHERE object_type=:1 AND object_name=:2",
                        [kind.upper(), name.upper()])
            if not cur.fetchone()[0]:
                cur.execute(statement)
        sql_file(cur, "02_odjazdy_lokalne.sql")
        if not is_a:
            for name in REMOTE_OBJECTS:
                cur.execute(f"GRANT SELECT ON {name} TO mpk_link_reader")
            for name in REPLICATED_TABLES:
                cur.execute(f"GRANT SELECT ON {name} TO mpk_link_reader")

    # Tabele odbiorcze pozostają oddzielone od fragmentu właścicielskiego.
    # GoldenGate wypełnia je przy ładowaniu początkowym i aktualizuje przez CDC.
    with connect(host, replica_user, owner_password) as conn, conn.cursor() as cur:
        replica_sql = (ROOT / "sql" / "08_replica_schema.sql").read_text(encoding="utf-8")
        replica_sql = "\n".join(line for line in replica_sql.splitlines()
                                  if not line.lstrip().startswith("--"))
        for statement in replica_sql.split(";"):
            if not statement.strip():
                continue
            name = statement.split()[2].strip().upper()
            cur.execute("SELECT COUNT(*) FROM user_tables WHERE table_name=:1", [name])
            if not cur.fetchone()[0]:
                cur.execute(statement)
            grantee = "mpk_owner" if is_a else "mpk_link_reader"
            cur.execute(f"GRANT SELECT ON {name} TO {grantee}")


def validate_remote(host):
    """Odrzuca adres lokalny, który nie może wskazywać zdalnego węzła B."""
    try:
        address = ip_address(host)
    except ValueError:
        address = None
    if host.lower().rstrip(".") == "localhost" or (address and (address.is_loopback or address.is_unspecified)):
        raise ValueError("Podaj adres sieciowy fizycznego komputera B")


def init_cluster(host_b):
    """Inicjalizuje schematy, łącze bazodanowe i widoki rozproszone A–B."""
    validate_remote(host_b)
    descriptor = dsn(host_b)
    owner = password("Hasło MPK_OWNER (wspólne dla A i B): ")
    reader = password("Hasło MPK_LINK_READER (osobne): ")
    provision(host_b, False, owner, reader)
    provision("127.0.0.1", True, owner, reader)
    with connect("127.0.0.1", "mpk_owner", owner) as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM user_db_links WHERE db_link = 'MPK_B' OR db_link LIKE 'MPK_B.%'")
        if cur.fetchone()[0]:
            cur.execute("DROP DATABASE LINK mpk_b")
        sql_file(cur, "02_lacze.sql", reader_password=reader, descriptor=descriptor)
        cur.execute("SELECT COUNT(*) FROM mpk_owner.feed_info@mpk_b")
        cur.fetchone()
        sql_file(cur, "03_widoki.sql")
    print("Utworzono schematy, widoki i działające łącze MPK_B.")


def batch_insert(cur, table, records, column_count):
    """Wstawia rekordy do tabeli partiami, ograniczając liczbę wywołań SQL."""
    binds = ", ".join(f":{n}" for n in range(1, column_count + 1))
    query = f"INSERT INTO {table} VALUES ({binds})"
    batch = []
    for record in records:
        batch.append(record)
        if len(batch) == 5000:
            cur.executemany(query, batch)
            batch.clear()
    if batch:
        cur.executemany(query, batch)


def load_shard(cur, zf, files, number, sha, source):
    """Ładuje metadane, dane słownikowe i właściwy fragment migawki GTFS."""
    cur.execute("DELETE FROM feed_info")
    for table in ("stop_times", "trips", "routes", "service_days", "stops", "expected_counts"):
        cur.execute(f"DELETE FROM {table}")

    cur.execute("INSERT INTO feed_info VALUES (1,:1,:2,:3)", [sha, number, source])
    if number == 1:
        batch_insert(cur, "stops", feed.stops(zf, files), 4)
        batch_insert(cur, "service_days", feed.service_days(zf, files), 2)
    else:
        sql_file(cur, "04_replikacja.sql")

    total = Counter()
    line_ids = set()
    trip_nodes = {}

    def route_fragment():
        """Zwraca trasy przypisane do bieżącego węzła i zlicza całość GTFS."""
        for record in feed.routes(zf, files):
            total["routes"] += 1
            if feed.node_for(record[0]) == number:
                line_ids.add(record[0])
                yield record

    def trip_fragment():
        """Zwraca kursy tras lokalnych i zapamiętuje ich przypisanie do węzłów."""
        for record in feed.trips(zf, files):
            total["trips"] += 1
            trip_nodes[record[0]] = feed.node_for(record[1])
            if record[1] in line_ids:
                yield record

    def time_fragment():
        """Zwraca czasy przystanków należące do kursów bieżącego fragmentu."""
        for record in feed.stop_times(zf, files):
            total["stop_times"] += 1
            if trip_nodes[record[0]] == number:
                yield record

    batch_insert(cur, "routes", route_fragment(), 4)
    batch_insert(cur, "trips", trip_fragment(), 4)
    batch_insert(cur, "stop_times", time_fragment(), 4)
    if len(total) != len(TABLES):
        raise ValueError("Archiwum nie zawiera kompletu rekordów rozkładu")
    batch_insert(cur, "expected_counts", sorted(total.items()), 2)
    cur.execute("SELECT COUNT(*) FROM history_versions WHERE sha256=:1", [sha])
    if not cur.fetchone()[0]:
        sql_file(cur, "06_historia.sql")
        cur.execute("INSERT INTO history_versions VALUES (:1)", [sha])


def import_feed(host_b, archive, source_name, owner=None):
    """Waliduje archiwum i ładuje tę samą migawkę kolejno do węzłów B i A."""
    validate_remote(host_b)
    owner = owner or password("Hasło MPK_OWNER: ")
    with archive.open("rb") as handle:
        sha = hashlib.file_digest(handle, "sha256").hexdigest()
        handle.seek(0)
        with ZipFile(handle) as zf:
            files = validate_archive(zf)
            for number, host in ((1, host_b), (0, "127.0.0.1")):
                with connect(host, "mpk_owner", owner) as conn, conn.cursor() as cur:
                    if number == 0:
                        cur.execute("SELECT node_no, sha256 FROM mpk_owner.feed_info@mpk_b")
                        if cur.fetchone() != (1, sha):
                            raise RuntimeError("Łącze A nie wskazuje węzła B z importowaną migawką")
                    load_shard(cur, zf, files, number, sha, source_name)
                    conn.commit()
                    cur.execute("""BEGIN
                        DBMS_STATS.GATHER_SCHEMA_STATS(
                            ownname => USER, options => 'GATHER AUTO',
                            estimate_percent => DBMS_STATS.AUTO_SAMPLE_SIZE);
                        END;""")
                    print(f"Zapisano migawkę na węźle {'AB'[number]}.")
    print(f"SHA-256: {sha}")


def one(cur, sql):
    """Wykonuje zapytanie zwracające jedną wartość i odczytuje jej wynik."""
    cur.execute(sql)
    return cur.fetchone()[0]


def check_snapshot(cur):
    """Potwierdza obecność dwóch węzłów z identyczną migawką danych."""
    cur.execute("SELECT node_no, sha256, source_name FROM mpk_nodes ORDER BY node_no")
    nodes = cur.fetchall()
    if len(nodes) != 2 or [row[0] for row in nodes] != [0, 1] or nodes[0][1] != nodes[1][1]:
        raise RuntimeError("Brak wspólnej migawki na A i B. Zakończ import tego samego ZIP.")
    return nodes


def verify():
    """Sprawdza spójność migawki, rozłączność fragmentów i kopie słowników."""
    owner = password("Hasło MPK_OWNER: ")
    with connect("127.0.0.1", "mpk_owner", owner) as conn, conn.cursor() as cur:
        for number, sha, source in check_snapshot(cur):
            print(f"{'AB'[number]}: {source}, SHA-256 {sha}")
        cur.execute("""SELECT source_name, MIN(service_day), MAX(service_day), COUNT(*)
                       FROM mpk_history GROUP BY sha256, source_name ORDER BY MIN(service_day)""")
        history_rows = cur.fetchall()
        if not history_rows:
            raise RuntimeError("Brak wspólnych wersji historii na A i B")
        for name, start, end, count in history_rows:
            print(f"Historia: {name}, {start:%Y-%m-%d} – {end:%Y-%m-%d}, {count} rekordów linia/dzień")
        for table in TABLES:
            left = one(cur, f"SELECT COUNT(*) FROM {table}")
            right = one(cur, f"SELECT COUNT(*) FROM mpk_owner.{table}@mpk_b")
            overlap = one(cur, f"""SELECT COUNT(*) FROM {table} a
                JOIN mpk_owner.{table}@mpk_b b ON {KEYS[table]}""")
            expected = one(cur, f"SELECT total_rows FROM expected_counts WHERE table_name='{table}'")
            print(f"{table}: A={left}, B={right}, GTFS={expected}, część wspólna={overlap}")
            if not left or not right or overlap or left + right != expected:
                raise RuntimeError(f"Błąd weryfikacji fragmentów: {table}")
        for table, columns in (("stops", "stop_id, stop_name, stop_lat, stop_lon"),
                               ("service_days", "service_id, service_date")):
            local = f"SELECT {columns} FROM {table}"
            remote = f"SELECT {columns} FROM mpk_owner.{table}@mpk_b"
            for first, second in ((local, remote), (remote, local)):
                if one(cur, f"SELECT COUNT(*) FROM ({first} MINUS {second})"):
                    raise RuntimeError(f"Różnica między kopiami: {table}")
            print(f"{table}: zgodne kopie na A i B")
        cur.execute("""SELECT service_date FROM (SELECT DISTINCT service_date FROM service_days)
                       ORDER BY ABS(service_date - TRUNC(SYSDATE)), service_date
                       FETCH FIRST 14 ROWS ONLY""")
        days = [row[0] for row in cur.fetchall()]
        for day in days:
            cur.execute("""SELECT stop_id FROM mpk_departures WHERE service_date=:1
                           GROUP BY stop_id HAVING COUNT(DISTINCT node_no)=2
                           ORDER BY stop_id FETCH FIRST 1 ROW ONLY""", [day])
            row = cur.fetchone()
            if row is not None:
                print(f"Przykład do pokazu: przystanek {row[0]}, dzień obsługi {day:%Y-%m-%d}")
                break
        else:
            raise RuntimeError("W 14 sprawdzonych dniach nie znaleziono odjazdów z obu węzłów na jednym przystanku")


def verify_replication():
    """Porównuje schematy właścicielskie z replikami GoldenGate na drugim węźle."""
    owner = password("Hasło MPK_OWNER: ")
    with connect("127.0.0.1", "mpk_owner", owner) as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM mpk_owner.feed_info@mpk_b")
        cur.fetchone()  # Błąd zapytania jawnie sygnalizuje niedostępność łącza A–B.
        mismatches = []
        for table in REPLICATED_TABLES:
            directions = (
                ("B->A", f"mpk_owner.{table}@mpk_b", f"mpk_replica_b.{table}"),
                ("A->B", table, f"mpk_replica_a.{table}@mpk_b"),
            )
            for direction, source, target in directions:
                source_count = one(cur, f"SELECT COUNT(*) FROM {source}")
                target_count = one(cur, f"SELECT COUNT(*) FROM {target}")
                source_only = one(cur, f"SELECT COUNT(*) FROM (SELECT * FROM {source} MINUS SELECT * FROM {target})")
                target_only = one(cur, f"SELECT COUNT(*) FROM (SELECT * FROM {target} MINUS SELECT * FROM {source})")
                print(f"{direction} {table}: source={source_count}, replica={target_count}, "
                      f"missing={source_only}, extra={target_only}")
                if source_only or target_only:
                    mismatches.append((direction, table, source_only, target_only))
        if mismatches:
            raise RuntimeError("Repliki różnią się od właścicieli; sprawdź status GoldenGate, przywróć połączenie i ponów kontrolę.")
        print("OK: wszystkie tabele objęte replikacją są zgodne w obu kierunkach.")


def replication_probe(host_b, timeout=60):
    """Sprawdza propagację INSERT, UPDATE i DELETE przez CDC w obu kierunkach."""
    validate_remote(host_b)
    owner = password("Hasło MPK_OWNER (wspólne dla A i B): ")
    run_id = uuid.uuid4().hex
    updated_id = run_id[1:] + run_id[:1]
    a = connect("127.0.0.1", "mpk_owner", owner)
    b = connect(host_b, "mpk_owner", owner)
    try:
        with a.cursor() as cur:
            cur.execute("INSERT INTO mpk_tx_probe (run_id) VALUES (:1)", [run_id])
        with b.cursor() as cur:
            cur.execute("INSERT INTO mpk_tx_probe (run_id) VALUES (:1)", [run_id])
        a.commit()
        b.commit()
        print(f"Próba {run_id}: zatwierdzono INSERT na A i B; oczekiwanie na zastosowanie zmian.")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with a.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM mpk_replica_b.mpk_tx_probe WHERE run_id=:1", [run_id])
                from_b = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM mpk_replica_a.mpk_tx_probe@mpk_b WHERE run_id=:1", [run_id])
                from_a = cur.fetchone()[0]
            if from_a == 1 and from_b == 1:
                print("INSERT potwierdzony na obu replikach (A→B i B→A).")
                break
            time.sleep(2)
        else:
            raise RuntimeError(f"Przekroczono limit {timeout} s: INSERT nie dotarł do obu replik (A→B={from_a}, B→A={from_b}). Sprawdź pipeline i połączenie.")
        for conn in (a, b):
            with conn.cursor() as cur:
                cur.execute("UPDATE mpk_tx_probe SET run_id=:1 WHERE run_id=:2", [updated_id, run_id])
            conn.commit()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with a.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM mpk_replica_b.mpk_tx_probe WHERE run_id=:1", [updated_id])
                from_b = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM mpk_replica_a.mpk_tx_probe@mpk_b WHERE run_id=:1", [updated_id])
                from_a = cur.fetchone()[0]
            if from_a == 1 and from_b == 1:
                print("UPDATE (zmiana klucza) potwierdzony na obu replikach.")
                break
            time.sleep(2)
        else:
            raise RuntimeError(f"Przekroczono limit {timeout} s: UPDATE nie dotarł do obu replik (A→B={from_a}, B→A={from_b}).")
    finally:
        # Usuwany jest wyłącznie rekord tej próby; tabela techniczna nie zawiera danych użytkowników.
        with a.cursor() as cur:
            cur.execute("DELETE FROM mpk_tx_probe WHERE run_id IN (:1, :2)", [run_id, updated_id])
        with b.cursor() as cur:
            cur.execute("DELETE FROM mpk_tx_probe WHERE run_id IN (:1, :2)", [run_id, updated_id])
        a.commit()
        b.commit()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with a.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM mpk_replica_b.mpk_tx_probe WHERE run_id IN (:1, :2)",
                            [run_id, updated_id])
                from_b = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM mpk_replica_a.mpk_tx_probe@mpk_b WHERE run_id IN (:1, :2)",
                            [run_id, updated_id])
                from_a = cur.fetchone()[0]
            if from_a == 0 and from_b == 0:
                print("DELETE potwierdzony na obu replikach; rekord próbny posprzątany.")
                break
            time.sleep(2)
        else:
            cleanup_error = f"DELETE źródłowy wykonany, ale repliki nadal zawierają rekord (A→B={from_b}, B→A={from_a}); sprawdź pipeline."
        a.close()
        b.close()
        if "cleanup_error" in locals():
            raise RuntimeError(cleanup_error)


KEYS = {
    "routes": "a.route_id = b.route_id",
    "trips": "a.trip_id = b.trip_id",
    "stop_times": "a.trip_id = b.trip_id AND a.stop_sequence = b.stop_sequence",
}
