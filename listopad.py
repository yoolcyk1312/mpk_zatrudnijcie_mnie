"""Pobieranie i walidacja listopadowych wydań GTFS do porównania na A."""
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

from mpk.feed import service_days
from mpk.gtfs import validate_archive

DATA = Path(__file__).resolve().parent / "dane"
EDITIONS = (("2026-11-16", 162), ("2026-11-23", 164))


def prepare():
    """Pobiera brakujące wydania GTFS i sprawdza ich daty oraz zawartość."""
    DATA.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=DATA) as temp:
        for day, resource in EDITIONS:
            target = DATA / f"Wroclaw_{day}.zip"
            source = target
            if not target.exists():
                source = Path(temp) / target.name
                with urlopen(f"https://open-data.cui.wroclaw.pl/hdb/download/{resource}/",
                             timeout=120) as response, source.open("wb") as out:
                    copyfileobj(response, out)
            with ZipFile(source) as archive:
                files = validate_archive(archive)
                if not any(d.isoformat() == day for _, d in service_days(archive, files)):
                    raise ValueError(f"Archiwum nie zawiera dnia {day}")
            if source != target:
                source.replace(target)
            print(f"Gotowe: {target.name}")


if __name__ == "__main__":
    prepare()
