"""Pobieranie danych rozkładowych i pozycji pojazdów z portalu Wrocławia."""

from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

GTFS_CATALOG = "https://open-data.cui.wroclaw.pl/hdb/ft/6/"
VEHICLE_JSON = "https://open-data.cui.wroclaw.pl/hdb/db/14?download=json"
ALLOWED_HOSTS = {"open-data.cui.wroclaw.pl", "www.wroclaw.pl"}
MAX_ZIP = 50 * 1024 * 1024


def latest_gtfs_url(html: str, catalog_url: str = GTFS_CATALOG) -> str:
    """Wyszukuje najnowszy odnośnik do archiwum GTFS w katalogu miasta."""
    page = BeautifulSoup(html, "html.parser")
    # Katalog porządkuje odnośniki do pobrania od najnowszych.
    links = [
        urljoin(catalog_url, a.get("href", ""))
        for a in page.select("a[href]")
        if "/hdb/download/" in a.get("href", "")
    ]
    if not links:
        raise ValueError("Nie znaleziono odnośnika ZIP w katalogu GTFS")
    return links[0]


def _safe_url(url: str):
    """Sprawdza, czy adres wskazuje dozwoloną domenę HTTPS miasta."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError("Dozwolone tylko oficjalne adresy HTTPS miasta Wrocławia")


def download_latest_gtfs() -> tuple[bytes, str]:
    """Pobiera najnowsze archiwum GTFS i zwraca jego bajty oraz adres źródła."""
    with httpx.Client(timeout=90, follow_redirects=True) as client:
        listing = client.get(GTFS_CATALOG)
        listing.raise_for_status()
        url = latest_gtfs_url(listing.text)
        _safe_url(url)
        with client.stream("GET", url) as response:
            response.raise_for_status()
            size = 0
            buffer = bytearray()
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > MAX_ZIP:
                    raise ValueError("GTFS ZIP jest większy niż 50 MB")
                buffer.extend(chunk)
    return bytes(buffer), url


def download_vehicle_snapshot():
    """Pobiera bieżącą migawkę pozycji pojazdów w formacie JSON."""
    with httpx.Client(timeout=45, follow_redirects=True) as client:
        r = client.get(VEHICLE_JSON)
        r.raise_for_status()
        return r.json()
