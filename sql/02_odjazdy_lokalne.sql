CREATE OR REPLACE VIEW local_departures AS
SELECT st.stop_id, d.service_date, st.departure_seconds, t.trip_id,
       st.stop_sequence, r.route_id, r.route_short_name, r.route_type, t.trip_headsign
FROM stop_times st
JOIN trips t ON t.trip_id = st.trip_id
JOIN routes r ON r.route_id = t.route_id
JOIN service_days d ON d.service_id = t.service_id
WHERE st.departure_seconds IS NOT NULL;

-- Widok obiektowy zachowuje relacyjną tabelę jako źródło prawdy,
-- a stop_id pełni funkcję stabilnego identyfikatora obiektu Oracle.
CREATE OR REPLACE VIEW mpk_stop_objects OF mpk_stop_t
WITH OBJECT IDENTIFIER (stop_id) AS
SELECT stop_id, stop_name, stop_lat, stop_lon
FROM stops;
