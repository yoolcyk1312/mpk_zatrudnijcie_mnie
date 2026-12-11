"""Widoki rozkładu z Oracle i geometrii ze zgodnego archiwum GTFS."""
from collections import Counter
from datetime import date
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from .gtfs import formatted_time, gtfs_seconds, rows, validate_archive
from .web import h, table, stop_bindings, stop_matches

DATA = Path(os.environ.get("MPK_DATA_DIR", Path(__file__).resolve().parent.parent / "dane"))


def field(params, key, default=""):
    """Pobiera i normalizuje pierwszą wartość wskazanego parametru formularza."""
    return params.get(key, [default])[0][:128].strip()


def stops(cur):
    """Zwraca uporządkowaną listę przystanków wraz ze współrzędnymi."""
    cur.execute("SELECT stop_id, stop_name, stop_lat, stop_lon FROM stops ORDER BY stop_name, stop_id")
    return cur.fetchall()


def choices(items, selected):
    """Buduje bezpieczne opcje HTML z uwzględnieniem wybranego elementu."""
    return "".join(f'<option value="{h(key)}"{" selected" if key == selected else ""}>{h(label)}</option>'
                   for key, label in items)


def map_view(points, path=(), gps=False):
    """Tworzy fragment strony z mapą i jej danymi w formacie JSON."""
    payload = json.dumps(dict(points=points, path=path, gps=gps), ensure_ascii=False).replace("<", r"\u003c")
    return ('<link rel="stylesheet" href="/assets/leaflet.css"><div id="map" aria-label="Mapa Wrocławia"></div>'
            f'<script type="application/json" id="mapdata">{payload}</script>'
            '<script src="/assets/leaflet.js"></script><script src="/assets/map.js"></script>')


@lru_cache(maxsize=2)
def geometries(filename, signature, mtime, size):
    """Odczytuje przebiegi kursów z archiwum GTFS zgodnego z sumą SHA-256."""
    from collections import defaultdict
    with open(filename, "rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != signature:
            return {}, {}
        source.seek(0)
        with ZipFile(source) as archive:
            files = validate_archive(archive)
            trip_shapes = {r["trip_id"]: r["shape_id"] for r in rows(archive, files, "trips.txt") if r.get("shape_id")}
            shapes = defaultdict(list)
            for r in rows(archive, files, "shapes.txt"):
                shapes[r["shape_id"]].append((int(r["shape_pt_sequence"]), float(r["shape_pt_lat"]), float(r["shape_pt_lon"])))
            return trip_shapes, {k: [(lat, lon) for _, lat, lon in sorted(v)] for k, v in shapes.items()}


def network(cur, params, snapshot):
    """Prezentuje przystanki lub przebieg wybranej linii i kursu na mapie."""
    cur.execute("SELECT route_id, COALESCE(route_short_name,route_id), route_long_name, node_no FROM mpk_routes ORDER BY route_short_name,route_id")
    routes = cur.fetchall()
    route = field(params, "route")
    selection = choices([("", "Wszystkie przystanki")] + [(i, f"{n} · {title or 'linia'}") for i,n,title,_ in routes], route)
    form = f'<form><label>Linia<select name="route">{selection}</select></label><button>Pokaż</button></form>'
    if not route:
        points = [(float(lat), float(lon), name, i) for i,name,lat,lon in stops(cur) if lat is not None and lon is not None]
        return "<h2>Mapa przystanków</h2>" + form + map_view(points)
    shard = next((n for i,_,_,n in routes if i == route), None)
    if shard is None:
        raise ValueError("Nieznana linia")
    prefix, suffix = ("","") if shard == 0 else ("mpk_owner.","@mpk_b")
    trips = prefix + "trips" + suffix
    times = prefix + "stop_times" + suffix
    cur.execute(f"""SELECT t.trip_id, t.trip_headsign, MIN(s.departure_seconds)
                    FROM {trips} t JOIN {times} s ON s.trip_id=t.trip_id
                    WHERE t.route_id=:1 GROUP BY t.trip_id,t.trip_headsign
                    ORDER BY t.trip_headsign, MIN(s.departure_seconds),t.trip_id""",[route])
    variants = cur.fetchall()
    if not variants:
        return form + "<p>Brak kursów tej linii.</p>"
    trip = field(params, "trip", variants[0][0])
    if not any(i == trip for i,_,_ in variants):
        raise ValueError("Kurs nie należy do wybranej linii.")
    labels = [f"{dest or 'Bez nazwy kierunku'} · odjazd {formatted_time(t) or '—'}" for _,dest,t in variants]
    totals = Counter(labels)
    seen = {}
    options = []
    for (identifier, _, _), label in zip(variants, labels):
        seen[label] = seen.get(label, 0) + 1
        display = f"{label} · wariant {seen[label]}" if totals[label] > 1 else label
        options.append((identifier, display))
    picker = choices(options,trip)
    form += f'<form><input type="hidden" name="route" value="{h(route)}"><label>Kierunek i kurs<select name="trip">{picker}</select></label><button>Pokaż kurs</button></form>'
    cur.execute(f"""SELECT s.stop_lat,s.stop_lon,s.stop_name,s.stop_id,t.departure_seconds
                    FROM {times} t JOIN stops s ON s.stop_id=t.stop_id WHERE t.trip_id=:1 ORDER BY t.stop_sequence""",[trip])
    schedule = cur.fetchall()
    points = [(float(a),float(b),name,i) for a,b,name,i,_ in schedule if a is not None and b is not None]
    path = []
    archive = DATA / Path(snapshot[2]).name
    if archive.is_file():
        try:
            stat = archive.stat()
            trip_shapes, shapes = geometries(archive,snapshot[1],stat.st_mtime_ns,stat.st_size)
            path = shapes.get(trip_shapes.get(trip), [])
        except (BadZipFile, OSError, KeyError, ValueError):
            pass
    caption = "Przebieg z shapes.txt." if path else "Schemat połączeń między kolejnymi przystankami."
    return ("<h2>Trasa i rozkład kursu</h2>" + form + map_view(points,path or [p[:2] for p in points])
            + f"<p>{caption}</p>" + table(("Przystanek","Odjazd"),[(n,formatted_time(t)) for _,_,n,_,t in schedule]))


def day_field(cur, params):
    """Zwraca wybrany dzień obsługi albo najbliższy dzień z rozkładu."""
    raw = field(params,"day")
    if raw:
        return date.fromisoformat(raw)
    cur.execute("SELECT service_date FROM service_days ORDER BY ABS(service_date-TRUNC(SYSDATE)),service_date FETCH FIRST 1 ROW ONLY")
    row = cur.fetchone()
    return row[0].date() if row else date.today()


def stop_inputs(cur):
    """Tworzy listę podpowiedzi nazw przystanków do formularza wyszukiwania."""
    cur.execute("SELECT DISTINCT stop_name FROM stops ORDER BY stop_name")
    return '<datalist id="stoplist">' + "".join(f'<option value="{h(row[0])}"></option>' for row in cur) + '</datalist>'


def connections(cur, params):
    """Wyszukuje bezpośrednie kursy między przystankami w wybranym dniu."""
    day = day_field(cur,params)
    start, end, clock = field(params,"start"),field(params,"end"),field(params,"time","08:00")
    threshold = gtfs_seconds(clock + ":00")
    form = (f'<h2>Połączenia bezpośrednie</h2><form><label>Z przystanku<input name="start" list="stoplist" value="{h(start)}" required></label>'
            f'<label>Do przystanku<input name="end" list="stoplist" value="{h(end)}" required></label>'
            f'<label>Dzień<input type="date" name="day" value="{day}" required></label><label>Od godziny GTFS<input name="time" value="{h(clock)}" required></label>'
            '<button>Szukaj</button></form>' + stop_inputs(cur))
    if not start or not end:
        return form
    starts = stop_matches(cur, start, allow_id=False)
    ends = stop_matches(cur, end, allow_id=False)
    if not starts:
        return form + "<p>Nie znaleziono przystanku początkowego o tej nazwie.</p>"
    if not ends:
        return form + "<p>Nie znaleziono przystanku docelowego o tej nazwie.</p>"
    src_ids = [row[0] for row in starts]
    dst_ids = [row[0] for row in ends]
    if set(src_ids) == set(dst_ids):
        return form + "<p>Wybierz dwa różne przystanki.</p>"
    src_clause, src_args = stop_bindings("src", src_ids)
    dst_clause, dst_args = stop_bindings("dst", dst_ids)
    cur.execute(f"""SELECT a.stop_id,b.stop_id,a.departure_seconds,b.departure_seconds,
               COALESCE(a.route_short_name,a.route_id),a.trip_headsign,a.node_no
        FROM mpk_departures a JOIN mpk_departures b ON a.node_no=b.node_no AND a.trip_id=b.trip_id AND a.service_date=b.service_date
        WHERE a.service_date=:day AND a.stop_id IN ({src_clause}) AND b.stop_id IN ({dst_clause}) AND b.stop_sequence>a.stop_sequence
        AND a.departure_seconds>=:t AND b.departure_seconds>=a.departure_seconds
        ORDER BY a.departure_seconds,b.departure_seconds,a.trip_id FETCH FIRST 50 ROWS ONLY""",
        {"day":day,"t":threshold,**src_args,**dst_args})
    result = [(starts[0][1], ends[0][1], formatted_time(a), formatted_time(b), line, direction, "AB"[n])
              for _, _, a, b, line, direction, n in cur]
    note = "<p class='note'>Dla powtarzających się nazw sprawdzono wszystkie przystanki i dopasowano te, które leżą na tym samym kursie.</p>" if len(src_ids)>1 or len(dst_ids)>1 else ""
    return form + note + (table(("Z przystanku","Do przystanku","Odjazd","Przyjazd","Linia","Kierunek","Węzeł"),result)
                          if result else "<p>Brak bezpośredniego kursu w podanym dniu po tej godzinie.</p>")


def analysis(cur, params):
    """Przygotowuje zestawienie natężenia odjazdów i częstotliwości kursów."""
    day = day_field(cur,params)
    site = field(params,"stop")
    hour = int(field(params,"hour","7"))
    if not 0 <= hour <= 47:
        raise ValueError("Godzina GTFS musi być z zakresu 0–47.")
    form = (f'<h2>Ruch rozkładowy</h2><form><label>Dzień<input name="day" type="date" value="{day}"></label>'
            f'<label>Godzina GTFS<input type="number" name="hour" min="0" max="47" value="{hour}"></label>'
            f'<label>Przystanek (opcjonalnie)<input name="stop" list="stoplist" value="{h(site)}"></label><button>Przelicz</button></form>'+stop_inputs(cur))
    site_matches = stop_matches(cur, site) if site else []
    if site and not site_matches:
        return form + "<p>Nie znaleziono przystanku o tej nazwie.</p>"
    site_clause, site_args = stop_bindings("site", [row[0] for row in site_matches]) if site else ("", {})
    condition = f" AND stop_id IN ({site_clause})" if site else ""
    args = {"day":day, **site_args}
    cur.execute("SELECT FLOOR(departure_seconds/3600), COUNT(*) FROM mpk_departures WHERE service_date=:day"+condition+" GROUP BY FLOOR(departure_seconds/3600) ORDER BY 1",args)
    hours = cur.fetchall()
    if not hours:
        return form + "<p>Brak odjazdów dla wybranego dnia lub przystanku.</p>"
    maximum=max(n for _,n in hours)
    chart='<ul class="chart">'+''.join(f'<li><span>{hr:02}:00</span><meter min="0" max="{maximum}" value="{n}"></meter><strong>{n}</strong></li>' for hr,n in hours)+'</ul>'
    cur.execute("""WITH seq AS (SELECT node_no,trip_id,route_id,stop_id,departure_seconds,
        LEAD(stop_id) OVER(PARTITION BY node_no,trip_id ORDER BY stop_sequence) AS next_stop
        FROM mpk_departures WHERE service_date=:day)
        SELECT s.stop_name,COUNT(*),COUNT(DISTINCT route_id),COUNT(DISTINCT next_stop)
        FROM seq JOIN stops s ON s.stop_id=seq.stop_id WHERE departure_seconds>=:t AND departure_seconds<:u
        GROUP BY s.stop_name ORDER BY COUNT(DISTINCT route_id) DESC,COUNT(*) DESC,s.stop_name FETCH FIRST 20 ROWS ONLY""",
        day=day,t=3600*hour,u=3600*(hour+1))
    body = form + '<h3>Zaplanowane odjazdy w kolejnych godzinach</h3>' + chart + f'<h3>Węzły całej sieci · {hour:02}:00–{hour+1:02}:00</h3>'+table(("Przystanek","Odjazdy","Linie","Różne następne przystanki"),cur.fetchall())
    if site:
        cur.execute(f"""WITH gaps AS (SELECT route_id, route_short_name,trip_headsign,departure_seconds,
            departure_seconds-LAG(departure_seconds) OVER(PARTITION BY route_id,trip_headsign ORDER BY departure_seconds,trip_id) gap
            FROM mpk_departures WHERE service_date=:day AND stop_id IN ({site_clause}))
            SELECT COALESCE(route_short_name,route_id),trip_headsign,COUNT(*),ROUND(AVG(gap)/60,1)
            FROM gaps WHERE departure_seconds>=:t AND departure_seconds<:u GROUP BY route_id,route_short_name,trip_headsign ORDER BY 1,2""",
            {"day":day,"t":3600*hour,"u":3600*(hour+1),**site_args})
        body += '<h3>Częstotliwość na wybranym przystanku</h3>'+table(("Linia","Kierunek","Odjazdy","Średni odstęp od poprzedniego kursu [min]"),cur.fetchall())
    cur.execute("""SELECT TRUNC(service_day)-TRUNC(service_day,'IW'), AVG(n) FROM (
        SELECT service_day, SUM(trip_count) n FROM mpk_history
        WHERE sha256=(SELECT sha256 FROM feed_info WHERE node_no=0) GROUP BY service_day)
        GROUP BY TRUNC(service_day)-TRUNC(service_day,'IW') ORDER BY 1""")
    weekdays=("Poniedziałek","Wtorek","Środa","Czwartek","Piątek","Sobota","Niedziela")
    body += "<h3>Średnia liczba kursów w dniu tygodnia</h3><p>Wszystkie dni obsługi zapisane w bieżącej wersji rozkładu.</p>"+table(("Dzień tygodnia","Kursy całej sieci"),[(weekdays[int(i)],round(n,1)) for i,n in cur])
    return body
