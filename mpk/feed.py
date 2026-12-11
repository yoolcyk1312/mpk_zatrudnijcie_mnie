"""Przydział linii i przygotowanie rekordów z archiwum GTFS."""

from datetime import timedelta
from zlib import crc32

from .gtfs import gtfs_date, gtfs_seconds, point, rows


def node_for(route_id):
    """Przypisuje identyfikator trasy do węzła na podstawie CRC32."""
    return crc32(route_id.encode("utf-8")) % 2


def stops(zf, files):
    """Odczytuje przystanki GTFS i przygotowuje ich współrzędne geograficzne."""
    for row in rows(zf, files, "stops.txt"):
        lon, lat = point(row.get("stop_lon"), row.get("stop_lat"))
        yield row["stop_id"], row.get("stop_name") or row["stop_id"], lat, lon


def service_days(zf, files):
    """Wyznacza dni obsługi na podstawie kalendarza i wyjątków GTFS."""
    days = set()
    weekdays = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    for row in rows(zf, files, "calendar.txt"):
        day = gtfs_date(row["start_date"])
        end = gtfs_date(row["end_date"])
        if not day or not end or not 0 <= (end - day).days <= 3660:
            raise ValueError("Nieprawidłowy zakres kalendarza GTFS")
        while day <= end:
            if row[weekdays[day.weekday()]] == "1":
                days.add((row["service_id"], day))
            day += timedelta(days=1)
    for row in rows(zf, files, "calendar_dates.txt"):
        entry = (row["service_id"], gtfs_date(row["date"]))
        if row["exception_type"] == "1":
            days.add(entry)
        elif row["exception_type"] == "2":
            days.discard(entry)
        else:
            raise ValueError("Nieprawidłowy wyjątek GTFS")
    retained = sorted(days)
    if not retained:
        raise ValueError("Kalendarz GTFS nie zawiera dni obsługi.")
    return retained


def routes(zf, files):
    """Odczytuje trasy GTFS wraz z nazwami i typami transportu."""
    for row in rows(zf, files, "routes.txt"):
        yield row["route_id"], row.get("route_short_name"), row.get("route_long_name"), int(row["route_type"])


def trips(zf, files):
    """Odczytuje kursy GTFS wraz z przypisaną trasą i kierunkiem."""
    for row in rows(zf, files, "trips.txt"):
        yield row["trip_id"], row["route_id"], row["service_id"], row.get("trip_headsign")


def stop_times(zf, files):
    """Odczytuje czasy przejazdu między przystankami w ramach kursu."""
    for row in rows(zf, files, "stop_times.txt"):
        yield (row["trip_id"], int(row["stop_sequence"]), row["stop_id"],
               gtfs_seconds(row.get("departure_time")))
