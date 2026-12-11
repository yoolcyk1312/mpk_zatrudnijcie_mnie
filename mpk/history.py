"""Dzienne liczby zaplanowanych kursów według linii i wersji GTFS."""
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile

from . import feed
from .gtfs import validate_archive


def summary(archive):
    """Oblicza dzienne liczby kursów dla tras i wersji archiwum GTFS."""
    with archive.open("rb") as handle:
        sha = hashlib.file_digest(handle, "sha256").hexdigest()
        handle.seek(0)
        with ZipFile(handle) as zf:
            files = validate_archive(zf)
            routes = {r[0]: r[1] or r[0] for r in feed.routes(zf, files)}
            counts = Counter((r[1], r[2]) for r in feed.trips(zf, files))
            dates = defaultdict(list)
            for service, day in feed.service_days(zf, files):
                dates[service].append(day.isoformat())
            totals = Counter()
            for (route, service), count in counts.items():
                for day in dates[service]:
                    totals[day, route] += count
            return [(sha, archive.name, day, route, routes[route], n)
                    for (day, route), n in sorted(totals.items())]


def render(records):
    """Wstawia dane historii do szablonu HTML i zwraca gotową stronę."""
    template = Path(__file__).with_name("historia.html").read_text(encoding="utf-8")
    data = json.dumps(records, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return template.replace("/*DATA*/[]", data)
