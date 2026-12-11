import argparse
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from .gtfs import validate_archive


def main():
    """Konfiguruje i wykonuje polecenie interfejsu wiersza poleceń MPK."""
    parser = argparse.ArgumentParser(description="Rozproszona baza rozkładu MPK")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Utwórz schematy i łącze A → B")
    init.add_argument("--host-b", required=True)
    download = commands.add_parser("download", help="Pobierz GTFS Wrocławia")
    download.add_argument("--out", type=Path, default=Path("dane/gtfs_wroclaw.zip"))
    load = commands.add_parser("import", help="Zaimportuj obie części rozkładu")
    load.add_argument("--host-b", required=True)
    load.add_argument("archive", type=Path, nargs="+")
    commands.add_parser("verify", help="Sprawdź fragmentację, kopie słowników i widoki rozproszone")
    commands.add_parser("verify-replication", help="Porównaj repliki GoldenGate z danymi obu węzłów")
    probe = commands.add_parser("replication-probe", help="Sprawdź replikację INSERT/UPDATE/DELETE na rekordzie próbnym")
    probe.add_argument("--host-b", required=True)
    web = commands.add_parser("web", help="Uruchom panel WWW")
    web.add_argument("--port", type=int, default=8501)
    for name, description in (("experiment","Pomiary A/B i zapytania rozproszonego, próba transakcji"),("gps-save","Zapisz świeże pozycje GPS na B")):
        cmd = commands.add_parser(name,help=description)
        cmd.add_argument("--host-b",required=True)
    args = parser.parse_args()

    if args.command == "download":
        import httpx
        from io import BytesIO
        from .source import download_latest_gtfs
        try:
            data, url = download_latest_gtfs()
            with ZipFile(BytesIO(data)) as archive:
                validate_archive(archive)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            partial = args.out.with_suffix(".part")
            partial.write_bytes(data)
            partial.replace(args.out)
            print(f"{args.out}\nŹródło: {url}")
        except (BadZipFile, OSError, ValueError, httpx.HTTPError) as error:
            sys.exit(f"Pobieranie nie powiodło się: {error}. Pobierz ZIP ręcznie z portalu miasta.")
        return

    import oracledb
    from . import oracle
    try:
        if args.command == "init":
            oracle.init_cluster(args.host_b)
        elif args.command == "import":
            owner = oracle.password("Hasło MPK_OWNER: ")
            for archive in args.archive:
                oracle.import_feed(args.host_b, archive, archive.name, owner)
        elif args.command == "experiment":
            from .experiments import experiment
            experiment(args.host_b)
        elif args.command == "gps-save":
            from .vehicles import save
            import httpx
            try:
                save(args.host_b)
            except httpx.HTTPError as error:
                sys.exit(f"Źródło GPS niedostępne: {error}")
        elif args.command == "verify":
            oracle.verify()
        elif args.command == "verify-replication":
            oracle.verify_replication()
        elif args.command == "replication-probe":
            oracle.replication_probe(args.host_b)
        else:
            from .web import serve
            serve(args.port)
    except (BadZipFile, OSError, ValueError, KeyError, RuntimeError, oracledb.Error) as error:
        sys.exit(f"Błąd: {error}")


if __name__ == "__main__":
    main()
