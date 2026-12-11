"""Pozycje z miejskiego źródła i opcjonalny zapis próbki w Oracle na B."""
from datetime import datetime, timezone
from urllib.parse import urlencode
from functools import lru_cache
import time
import httpx
from .gps import positions_from_payload
from .oracle import connect,password,validate_remote
from .explore import map_view
from .web import h, table

URL="https://open-data.cui.wroclaw.pl/hdb/db/14?download=json"


@lru_cache(maxsize=1)
def snapshot(minute):
    """Pobiera i buforuje migawkę GPS dla bieżącej minuty."""
    response=httpx.get(URL,timeout=12,follow_redirects=True)
    response.raise_for_status()
    return positions_from_payload(response.json())


def vehicle_history(cur, vehicle, before):
    """Buduje widok historii zapisanych położeń wskazanego pojazdu."""
    binds = {"vehicle": vehicle}
    cutoff = ""
    if before:
        binds["before"] = datetime.strptime(before, "%Y%m%d%H%M%S%f")
        cutoff = " AND observed_utc < :before"
    cur.execute(f"""SELECT line_name, latitude, longitude, observed_utc
                    FROM mpk_owner.mpk_vehicle_pos@mpk_b
                    WHERE vehicle_id=:vehicle{cutoff}
                    ORDER BY observed_utc DESC FETCH FIRST 201 ROWS ONLY""", binds)
    records = cur.fetchall()
    heading = f'<h2>Historia położeń pojazdu {h(vehicle)}</h2><p><a href="/gps?archive=1">Wybierz inny pojazd</a></p>'
    if not records:
        return heading + "<p>Brak zapisanych obserwacji dla tego wyboru.</p>"
    points, rows = [], []
    for line, lat, lon, stamp in reversed(records[:200]):
        clock = stamp.strftime("%Y-%m-%d %H:%M:%S UTC")
        points.append((float(lat), float(lon), f"{clock} · linia {line or '—'}", vehicle))
        rows.append((clock, line, lat, lon))
    older = ""
    if len(records) > 200:
        query = urlencode(dict(archive=1, vehicle=vehicle, before=records[199][3].strftime("%Y%m%d%H%M%S%f")))
        older = f'<p><a href="/gps?{h(query)}">Starsze obserwacje</a></p>'
    return (heading + map_view(points, [p[:2] for p in points], gps=True)
            + "<p>Odcinki łączą kolejne zapisane pozycje na tej stronie.</p>"
            + table(("Czas obserwacji", "Linia", "Szerokość", "Długość"), rows) + older)


def vehicles(cur, params):
    """Wyświetla bieżące pozycje GPS albo archiwum obserwacji z węzła B."""
    picker = ""
    if params.get("archive")==["1"]:
        cur.execute("SELECT COUNT(*) FROM all_tables@mpk_b WHERE owner='MPK_OWNER' AND table_name='MPK_VEHICLE_POS'")
        if not cur.fetchone()[0]:
            return '<h2>Archiwum GPS</h2><p>Brak zapisanej próbki. Polecenie gps-save opisano w instrukcji.</p><a href="/gps">Bieżące pozycje</a>'
        vehicle = params.get("vehicle", [""])[0]
        if vehicle:
            return vehicle_history(cur, vehicle, params.get("before", [""])[0])
        cur.execute("""SELECT vehicle_id,line_name,latitude,longitude,observed_utc FROM
           (SELECT p.*,ROW_NUMBER() OVER(PARTITION BY vehicle_id ORDER BY observed_utc DESC) rn
            FROM mpk_owner.mpk_vehicle_pos@mpk_b p) WHERE rn=1 ORDER BY vehicle_id""")
        rows=[(i,l,float(a),float(b),t.strftime("%Y-%m-%d %H:%M UTC")) for i,l,a,b,t in cur]
        if rows:
            options = "".join(f'<option value="{h(i)}">{h(i)}</option>' for i, *_ in rows)
            picker = ('<form action="/gps"><input type="hidden" name="archive" value="1">'
                      '<label>Numer boczny pojazdu<select name="vehicle">' + options
                      + '</select></label><button>Pokaż historię położeń</button></form>')
        title="Ostatnia zapisana obserwacja każdego pojazdu"
    else:
        try:
            data,_=snapshot(int(time.time()//60))
        except (httpx.HTTPError,ValueError,KeyError):
            return '<h2>Pojazdy GPS</h2><p>Miejskie źródło pozycji jest niedostępne lub zmieniło format.</p><a href="/gps?archive=1">Zobacz zapisane obserwacje</a>'
        rows=[(p["vehicle_id"],p["line_name"],p["lat"],p["lon"],p["observed_at"].strftime("%Y-%m-%d %H:%M UTC")) for p in data]
        title="Pozycje pojazdów z ostatnich 30 minut"
    links='<p><a href="/gps">Odśwież bieżące pozycje</a> · <a href="/gps?archive=1">Archiwum węzła B</a></p>'
    if not rows:
        return f"<h2>{title}</h2>"+links+"<p>Brak obserwacji w tym widoku.</p>"
    return f"<h2>{title}</h2>"+links+picker+map_view([(a,b,f"{l or '—'} · pojazd {i} · {t}",i) for i,l,a,b,t in rows],gps=True)+table(("Pojazd","Linia","Czas obserwacji"),[(i,l,t) for i,l,_,_,t in rows])


def save(host):
    """Zapisuje na węźle B zweryfikowane i niepowtarzające się pozycje GPS."""
    validate_remote(host)
    data,rejected=snapshot(int(time.time()//60))
    if not data:
        print(f"Brak świeżych pozycji. Odrzucone rekordy: {rejected}")
        return
    with connect(host,"mpk_owner",password("Hasło MPK_OWNER: ")) as conn,conn.cursor() as cur:
        cur.execute("SELECT node_no FROM feed_info")
        if cur.fetchone()!=(1,):
            raise ValueError("Wybierz węzeł B.")
        cur.execute("SELECT COUNT(*) FROM user_tables WHERE table_name='MPK_VEHICLE_POS'")
        if not cur.fetchone()[0]:
            cur.execute("""CREATE TABLE mpk_vehicle_pos(vehicle_id VARCHAR2(64), observed_utc TIMESTAMP, line_name VARCHAR2(128),
                       latitude NUMBER, longitude NUMBER, PRIMARY KEY(vehicle_id,observed_utc))""")
        cur.execute("GRANT SELECT ON mpk_vehicle_pos TO mpk_link_reader")
        cur.executemany("""INSERT /*+ IGNORE_ROW_ON_DUPKEY_INDEX(mpk_vehicle_pos (vehicle_id,observed_utc)) */
                         INTO mpk_vehicle_pos VALUES (:1,:2,:3,:4,:5)""",[(p["vehicle_id"],p["observed_at"].astimezone(timezone.utc).replace(tzinfo=None),p["line_name"],p["lat"],p["lon"]) for p in data])
        conn.commit()
        print(f"Nowe obserwacje: {cur.rowcount}. Odrzucone rekordy: {rejected}.")
