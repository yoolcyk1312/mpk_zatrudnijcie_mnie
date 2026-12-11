"""Walidacja i odczyt GTFS, w tym godzin dnia obsługi przekraczających 24:00."""

import csv
import io
import re
import zipfile
from collections.abc import Iterator
from datetime import date

REQUIRED = ("stops.txt", "routes.txt", "trips.txt", "stop_times.txt")
OPTIONAL = ("calendar.txt", "calendar_dates.txt", "shapes.txt")


def validate_archive(zf: zipfile.ZipFile) -> dict[str, str]:
    """Sprawdza wymagane pliki archiwum i odrzuca niejednoznaczne nazwy."""
    files: dict[str, str] = {}
    for member in zf.infolist():
        if member.is_dir():
            continue
        name = member.filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if name in REQUIRED + OPTIONAL:
            if name in files:
                raise ValueError(f"Wiele plików o nazwie {name} w jednym ZIP")
            files[name] = member.filename
    missing = sorted(set(REQUIRED) - files.keys())
    if missing:
        raise ValueError(f"Brak wymaganych plików GTFS: {', '.join(missing)}")
    if "calendar.txt" not in files and "calendar_dates.txt" not in files:
        raise ValueError("Brak calendar.txt i calendar_dates.txt")
    if sum(x.file_size for x in zf.infolist()) > 1024 * 1024 * 1024:
        raise ValueError("Archiwum przekracza limit 1 GiB po rozpakowaniu")
    return files


def rows(zf: zipfile.ZipFile, filenames: dict[str, str], name: str) -> Iterator[dict[str, str]]:
    """Zwraca niepuste wiersze wskazanego pliku tekstowego GTFS."""
    if name not in filenames:
        return
    with zf.open(filenames[name]) as content:
        with io.TextIOWrapper(content, encoding="utf-8-sig", newline="") as text:
            reader = csv.DictReader(text)
            if not reader.fieldnames:
                raise ValueError(f"Pusty plik: {name}")
            for row in reader:
                if any((value or "").strip() for value in row.values()):
                    yield row


def gtfs_seconds(value: str | None) -> int | None:
    """Przelicza godzinę GTFS na sekundy bez zawijania po północy."""
    if not value:
        return None
    if not re.fullmatch(r"\d{1,3}:[0-5]\d:[0-5]\d", value):
        raise ValueError(f"Nieprawidłowa godzina GTFS: {value}")
    h, m, s = map(int, value.split(":"))
    return h * 3600 + m * 60 + s


def formatted_time(seconds: int | None) -> str | None:
    """Formatuje liczbę sekund jako godzinę GTFS, także powyżej 24:00."""
    if seconds is None:
        return None
    return f"{seconds // 3600:02}:{(seconds // 60) % 60:02}:{seconds % 60:02}"


def gtfs_date(value: str | None) -> date | None:
    """Konwertuje tekstową datę GTFS do obiektu daty."""
    if not value:
        return None
    return date(int(value[:4]), int(value[4:6]), int(value[6:8]))


def point(lon: str | float | None, lat: str | float | None) -> tuple[float | None, float | None]:
    """Waliduje długość i szerokość geograficzną oraz zwraca je jako liczby."""
    if lon in (None, "") or lat in (None, ""):
        return None, None
    x, y = float(lon), float(lat)
    if not (-180 <= x <= 180 and -90 <= y <= 90):
        raise ValueError(f"Nieprawidłowe współrzędne: {x}, {y}")
    return x, y
