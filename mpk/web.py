"""Lokalny panel WWW. Zapytania między węzłami wykonuje Oracle."""

from datetime import date
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import mimetypes
from urllib.parse import parse_qs, urlencode, urlsplit

import oracledb

from .gtfs import formatted_time
from .oracle import check_snapshot, dsn, password

CSS = Path(__file__).with_name("style.css")
TYPES = {0: "Tramwaj", 1: "Metro", 2: "Kolej", 3: "Autobus", 4: "Prom",
         5: "Tramwaj linowy", 6: "Kolej linowa", 7: "Kolej terenowa",
         11: "Trolejbus", 12: "Kolej jednoszynowa"}


def h(value):
    """Escapuje wartość przed umieszczeniem jej w treści HTML."""
    return escape(str(value if value is not None else "—"), quote=True)


def kind(code):
    """Zwraca polską nazwę rodzaju transportu dla kodu GTFS."""
    return TYPES.get(code, f"Typ GTFS {code}")


def node(number):
    """Zamienia numer węzła na oznaczenie A albo B."""
    return "AB"[number]


def table(headers, records):
    """Buduje tabelę HTML z bezpiecznie escapowanymi nagłówkami i danymi."""
    head = "".join(f"<th scope='col'>{h(value)}</th>" for value in headers)
    body = "".join("<tr>" + "".join(f"<td>{h(value)}</td>" for value in row) + "</tr>"
                   for row in records)
    return f"<div class='table'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def stop_matches(cur, value, *, allow_id=True):
    """Wyszukuje identyfikatory GTFS wszystkich przystanków o podanej nazwie."""
    value = value.strip()[:128]
    if not value:
        return []
    cur.execute("""SELECT stop_id, stop_name FROM stops
                   WHERE LOWER(TRIM(stop_name))=LOWER(TRIM(:name))
                   ORDER BY stop_id""", name=value)
    rows = cur.fetchall()
    if rows or not allow_id:
        return rows
    # Zachowuje obsługę wcześniej zapisanych adresów, nie pokazując ID w formularzu.
    cur.execute("SELECT stop_id, stop_name FROM stops WHERE stop_id=:id", id=value)
    row = cur.fetchone()
    return [row] if row else []


def stop_bindings(prefix, identifiers):
    """Tworzy bezpieczne wiązania SQL dla listy identyfikatorów przystanków."""
    names = [f"{prefix}{index}" for index in range(len(identifiers))]
    return ",".join(f":{name}" for name in names), dict(zip(names, identifiers))


def departures(cur, params):
    """Wyszukuje przystanki i prezentuje odjazdy w wybranym dniu obsługi."""
    search = params.get("q", [""])[0][:100].strip()
    selected_stop = params.get("stop", [""])[0][:128].strip()
    if "day" not in params:
        cur.execute("""SELECT service_date FROM service_days
                       ORDER BY ABS(service_date - TRUNC(SYSDATE)), service_date
                       FETCH FIRST 1 ROW ONLY""")
        nearest = cur.fetchone()
        if nearest:
            params["day"] = [nearest[0].strftime("%Y-%m-%d")]
    try:
        day = date.fromisoformat(params.get("day", [date.today().isoformat()])[0])
    except ValueError:
        raise ValueError("Podaj dzień w formacie RRRR-MM-DD") from None
    form = (f"<form><label>Nazwa przystanku<input type='search' name='q' list='stoplist' value='{h(search)}'></label>"
            f"<label>Dzień obsługi<input type='date' name='day' value='{day}' required></label>"
            "<button>Szukaj</button></form>" + stoplist(cur))

    if selected_stop:
        matches = stop_matches(cur, selected_stop)
        if not matches:
            raise ValueError("Nie znaleziono przystanku o podanej nazwie.")
        ids = [row[0] for row in matches]
        id_clause, id_params = stop_bindings("stop", ids)
        cur.execute(f"""SELECT departure_seconds, route_short_name, route_id,
                              trip_headsign, route_type, node_no
                       FROM mpk_departures
                       WHERE stop_id IN ({id_clause}) AND service_date=:day
                       ORDER BY departure_seconds, trip_id, stop_sequence
                       FETCH FIRST 200 ROWS ONLY""", {**id_params, "day": day})
        records = [(formatted_time(seconds), short or route, headsign, kind(code), node(number))
                   for seconds, short, route, headsign, code, number in cur]
        back = "/?" + urlencode({"q": search, "day": day})
        return (f"<p><a href='{h(back)}'>Wróć do listy przystanków</a></p>"
                f"<h2>{h(matches[0][1])}</h2><p>{day}</p>" +
                (f"<p class='note'>Uwzględniono wszystkie {len(ids)} lokalizacje o tej nazwie.</p>" if len(ids) > 1 else "") +
                (table(("Odjazd", "Linia", "Kierunek", "Środek transportu", "Węzeł"), records)
                 if records else "<p>Brak zaplanowanych odjazdów dla wybranego dnia obsługi.</p>") +
                "<p class='note'>Do 200 odjazdów. Godziny od 24:00 należą do wybranego dnia obsługi GTFS.</p>")

    cur.execute("""SELECT stop_name, COUNT(*) FROM stops
                   WHERE INSTR(LOWER(stop_name), LOWER(:term)) > 0
                      OR stop_name=(SELECT stop_name FROM stops WHERE stop_id=:stop_id)
                      OR :empty=1
                   GROUP BY stop_name ORDER BY stop_name FETCH FIRST 50 ROWS ONLY""",
                term=search, stop_id=search, empty=int(not search))
    names = cur.fetchall()
    links = []
    for name, count in names:
        if count > 1:
            # Pozwala wybierać osobno perony o tej samej nazwie; stop_id GTFS
            # wskazuje lokalizację fizyczną i zapobiega scalaniu kierunków.
            cur.execute("""SELECT stop_id, stop_lat, stop_lon FROM stops
                           WHERE LOWER(TRIM(stop_name))=LOWER(TRIM(:name))
                           ORDER BY stop_id""", name=name)
            locations = cur.fetchall()
            for stop_id, lat, lon in locations:
                url = "/?" + urlencode({"q": search, "stop": stop_id, "day": day})
                position = f"{lat}, {lon}" if lat is not None and lon is not None else "brak współrzędnych"
                links.append(f"<li><a href='{h(url)}'>{h(name)} · {h(stop_id)} <small>({h(position)})</small></a></li>")
        else:
            url = "/?" + urlencode({"q": search, "stop": name, "day": day})
            links.append(f"<li><a href='{h(url)}'>{h(name)}</a></li>")
    return form + ("<ul class='stops'>" + "".join(links) + "</ul>"
                   if links else "<p>Brak pasujących przystanków.</p>")


def stoplist(cur):
    """Buduje listę podpowiedzi nazw przystanków dla formularza HTML."""
    cur.execute("SELECT DISTINCT stop_name FROM mpk_stop_objects ORDER BY stop_name")
    options = "".join(f"<option value='{h(row[0])}'></option>" for row in cur)
    return f"<datalist id='stoplist'>{options}</datalist>"


def lines(cur, params=None):
    """Wyświetla zestawienie linii według węzłów i filtruje ich listę."""
    term = (params or {}).get("q", [""])[0][:100].strip()
    cur.execute("""SELECT node_no, route_type, COUNT(*) FROM mpk_routes
                   GROUP BY node_no, route_type ORDER BY node_no, route_type""")
    stats = [(node(number), kind(code), count) for number, code, count in cur]
    max_count = max((count for _, _, count in stats), default=1)
    chart = "".join(
        f"<li><span>{h(label)} · {h(transport)}</span>"
        f"<meter min='0' max='{max_count}' value='{count}' aria-label='{h(label)} · {h(transport)}'>"
        f"{count}</meter><strong>{count}</strong></li>" for label, transport, count in stats
    )
    cur.execute("""SELECT route_short_name, route_long_name, route_id, route_type, node_no
                   FROM mpk_routes WHERE :empty=1 OR INSTR(LOWER(route_short_name),LOWER(:term))>0
                   OR INSTR(LOWER(route_long_name),LOWER(:term))>0 OR route_id=:term
                   ORDER BY route_short_name, route_id""",empty=int(not term),term=term)
    records = list(cur)
    form = f'<form><label>Numer lub nazwa linii<input name="q" value="{h(term)}"></label><button>Szukaj</button></form>'
    entries = "".join(f"<tr><td><a href='/mapa?{h(urlencode({'route':identifier}))}'>{h(short or identifier)}</a></td>"
                      f"<td>{h(long)}</td><td>{h(kind(code))}</td><td>{node(number)}</td></tr>"
                      for short,long,identifier,code,number in records)
    return ("<h2>Liczba linii według węzła</h2>" +
            ("<ul class='chart'>" + chart + "</ul>" if chart else "<p>Brak linii.</p>") +
            "<h2>Linie</h2>" + form + ("<div class='table'><table><thead><tr><th>Linia</th><th>Nazwa</th><th>Środek transportu</th><th>Węzeł</th></tr></thead><tbody>"
            + entries + "</tbody></table></div>" if records else "<p>Brak pasujących linii.</p>"))



NAV = (("/", "Odjazdy"), ("/mapa", "Mapa"), ("/linie", "Linie"), ("/polaczenia", "Połączenia"),
       ("/analizy", "Analizy"), ("/historia", "Historia"), ("/gps", "GPS"), ("/wezly", "Węzły"))
ASSETS = CSS.parent / "assets"
STATIC_FILES = {"/assets/"+p.relative_to(ASSETS).as_posix():p for p in ASSETS.rglob("*") if p.is_file()}


def navigation(path):
    """Tworzy menu panelu i oznacza aktualnie otwartą stronę."""
    return "<nav aria-label='Nawigacja'>" + "".join(
        f'<a href="{url}"' + (' aria-current="page"' if path == url else '') + f'>{label}</a>'
        for url,label in NAV) + "</nav>"


def page(body, status="", path=""):
    """Opakowuje zawartość widoku we wspólny szablon strony panelu."""
    return ("<!doctype html><html lang='pl'><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>MPK Wrocław · rozkład GTFS</title><link rel='stylesheet' href='/style.css'>"
            "<header><div><h1>Rozkład jazdy Wrocławia</h1>"
            + navigation(path) + "</div>"
            "</header><main>" + status + body + "</main></html>")


def serve(port):
    """Uruchamia lokalny panel HTTP i pulę połączeń z bazą Oracle."""
    secret = password("Hasło MPK_OWNER: ")

    pool = oracledb.create_pool(user="mpk_owner", password=secret, dsn=dsn("127.0.0.1"),
                                min=1, max=6, increment=1, tcp_connect_timeout=5)

    class Handler(BaseHTTPRequestHandler):
        """Obsługuje żądania HTTP panelu i zwraca odpowiednie widoki."""

        def respond(self, status, body, content_type):
            """Wysyła odpowiedź HTTP z nagłówkami i treścią w UTF-8."""
            payload = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            """Obsługuje żądanie GET, wybiera widok i mapuje błędy na kody HTTP."""
            url = urlsplit(self.path)
            if url.path in STATIC_FILES:
                asset = STATIC_FILES[url.path]
                payload = asset.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(asset.name)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            if url.path == "/style.css":
                self.respond(200, CSS.read_text(encoding="utf-8"), "text/css; charset=utf-8")
                return
            code = 200
            status = ""
            try:
                if url.path not in dict(NAV):
                    self.respond(404, page("<p>Strona nie istnieje.</p>"), "text/html; charset=utf-8")
                    return
                with pool.acquire() as conn, conn.cursor() as cur:
                    cur.execute("SET TRANSACTION READ ONLY")
                    if url.path == "/wezly":
                        cur.execute("SELECT source_name FROM feed_info WHERE node_no=0")
                        local = cur.fetchone()
                        try:
                            check_snapshot(cur)
                        except (oracledb.Error,RuntimeError):
                            self.respond(200,page("<h2>Węzeł A dostępny</h2><p>Lokalna migawka: "+h(local[0] if local else None)+
                                "</p><p>Brak potwierdzenia wspólnej migawki na A i B. Sprawdź łącze i stan importu.</p>",path=url.path),"text/html; charset=utf-8")
                            return
                    if url.path == "/historia":
                        check_snapshot(cur)
                        from .history import render
                        cur.execute("""SELECT sha256, source_name, TO_CHAR(service_day,'YYYY-MM-DD'),
                                              route_id, line_name, trip_count FROM mpk_history
                                       ORDER BY service_day, sha256, route_id""")
                        self.respond(200, render(cur.fetchall()).replace("</header>", navigation("/historia")+"</header>"), "text/html; charset=utf-8")
                        return
                    nodes = check_snapshot(cur)
                    status = (f"<p class='status'>Węzły A i B · {h(nodes[0][2])} · "
                              f"SHA-256 {h(nodes[0][1][:12])}…</p>")
                    from .explore import analysis, connections, network
                    from .experiments import cluster
                    from .vehicles import vehicles
                    params = parse_qs(url.query,max_num_fields=10)
                    if url.path == "/mapa":
                        body = network(cur,params,nodes[0])
                    elif url.path == "/wezly":
                        body = cluster(cur,params,nodes)
                    elif url.path == "/linie":
                        body = lines(cur,params)
                    else:
                        views = {"/":departures, "/gps":vehicles, "/polaczenia":connections, "/analizy":analysis}
                        body = views[url.path](cur,params)
            except ValueError as error:
                code, body = 400, f"<p class='error'>{h(error)}</p>"
            except (oracledb.Error, RuntimeError) as error:
                self.log_error("%s", error)
                code = 503
                body = "<p class='error'>Nie udało się odczytać wspólnej migawki z A i B. Sprawdź połączenie i import.</p>"
            self.respond(code, page(body, status, url.path), "text/html; charset=utf-8")

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Panel MPK: http://127.0.0.1:{port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            pool.close(force=True)
