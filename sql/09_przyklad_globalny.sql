-- Uruchom jako MPK_OWNER na węźle A po imporcie i utworzeniu łącza MPK_B.
-- Podaj identyfikator przystanku i dzień obsługi z panelu. Widok globalny
-- korzysta z lokalnego fragmentu A i fragmentu B pobieranego przez DB Link.
-- Oczekiwane: odjazdy z obu węzłów, o ile tego dnia kursują linie z obu
-- fragmentów. NODE_NO rozróżnia źródło każdego wyniku.
SELECT node_no,
       route_short_name AS linia,
       trip_headsign AS kierunek,
       TO_CHAR(TRUNC(departure_seconds / 3600), 'FM990') || ':' ||
       TO_CHAR(TRUNC(MOD(departure_seconds, 3600) / 60), 'FM00') AS odjazd,
       trip_id
FROM mpk_departures
WHERE stop_id = :stop_id
  AND service_date = TO_DATE(:service_date, 'YYYY-MM-DD')
ORDER BY departure_seconds, node_no, trip_id
FETCH FIRST 50 ROWS ONLY;
