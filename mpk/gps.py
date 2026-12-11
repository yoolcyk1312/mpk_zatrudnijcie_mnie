"""Przetwarzanie miejskich migawek GPS z odrzucaniem nieaktualnych danych."""

from datetime import datetime, timedelta, timezone


def parse_position(
    row: dict, *, now: datetime | None = None, max_age_minutes: int = 30
) -> dict | None:
    """Waliduje pojedynczą pozycję pojazdu i normalizuje ją do wspólnego formatu."""
    if not isinstance(row, dict):
        return None
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Parametr now musi zawierać informację o strefie czasowej.")
    try:
        number = int(row.get("Nr_Boczny"))
        if number <= 0:
            return None
        lon = float(str(row["Ostatnia_Pozycja_Dlugosc"]).replace(",", "."))
        lat = float(str(row["Ostatnia_Pozycja_Szerokosc"]).replace(",", "."))
        # Przybliżony obszar aglomeracji wrocławskiej, a nie całej Polski.
        if not 16.6 <= lon <= 17.5 or not 50.75 <= lat <= 51.4:
            return None
        stamp = datetime.fromisoformat(str(row["Data_Aktualizacji"]).replace("Z", "+00:00"))
        if stamp.tzinfo is None:  # Źródło miejskie podaje lokalny czas ścienny.
            from zoneinfo import ZoneInfo

            stamp = stamp.replace(tzinfo=ZoneInfo("Europe/Warsaw"))
        stamp = stamp.astimezone(timezone.utc)
        if not -timedelta(minutes=5) <= (now - stamp) <= timedelta(minutes=max_age_minutes):
            return None
        return {
            "vehicle_id": str(number),
            "observed_at": stamp,
            "lat": lat,
            "lon": lon,
            "line_name": str(row.get("Nazwa_Linii") or "").strip() or None,
            "brigade": str(row.get("Brygada") or "").strip() or None,
            "raw": row,
        }
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def positions_from_payload(
    payload: dict, *, now: datetime | None = None, max_age_minutes: int = 30
):
    """Przetwarza odpowiedź JSON i zwraca zaakceptowane oraz odrzucone pozycje."""
    data = payload.get("dane") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise ValueError("Nieznany format JSON: oczekiwane pole dane jako lista")
    accepted = [
        p for row in data if (p := parse_position(row, now=now, max_age_minutes=max_age_minutes))
    ]
    return accepted, len(data) - len(accepted)
