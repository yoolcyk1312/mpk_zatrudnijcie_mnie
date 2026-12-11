SELECT node_no, sha256, source_name FROM mpk_nodes ORDER BY node_no;

SELECT node_no, route_type, COUNT(*) AS line_count
FROM mpk_routes GROUP BY node_no, route_type ORDER BY node_no, route_type;

SELECT COUNT(*) AS common_routes
FROM routes a JOIN mpk_owner.routes@mpk_b b ON a.route_id = b.route_id;

-- Podaj identyfikator znaleziony w aplikacji i dzień obsługi GTFS.
SELECT node_no, route_short_name, trip_headsign, departure_seconds
FROM mpk_departures
WHERE stop_id = :stop_id AND service_date = :service_date
ORDER BY departure_seconds, trip_id, stop_sequence
FETCH FIRST 50 ROWS ONLY;
