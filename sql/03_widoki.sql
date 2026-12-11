CREATE OR REPLACE VIEW mpk_nodes AS
SELECT node_no, sha256, source_name FROM feed_info
UNION ALL
SELECT node_no, sha256, source_name FROM mpk_owner.feed_info@mpk_b;

CREATE OR REPLACE VIEW mpk_routes AS
SELECT 0 AS node_no, route_id, route_short_name, route_long_name, route_type
FROM routes
UNION ALL
SELECT 1, route_id, route_short_name, route_long_name, route_type
FROM mpk_owner.routes@mpk_b;

CREATE OR REPLACE VIEW mpk_departures AS
SELECT 0 AS node_no, stop_id, service_date, departure_seconds, trip_id,
       stop_sequence, route_id, route_short_name, route_type, trip_headsign
FROM local_departures
UNION ALL
SELECT 1, stop_id, service_date, departure_seconds, trip_id,
       stop_sequence, route_id, route_short_name, route_type, trip_headsign
FROM mpk_owner.local_departures@mpk_b;

CREATE OR REPLACE VIEW mpk_history AS
SELECT h.sha256, h.source_name, h.service_day, h.route_id, h.line_name, h.trip_count
FROM route_history h
WHERE EXISTS (SELECT 1 FROM mpk_owner.history_versions@mpk_b b WHERE b.sha256=h.sha256)
UNION ALL
SELECT h.sha256, h.source_name, h.service_day, h.route_id, h.line_name, h.trip_count
FROM mpk_owner.route_history@mpk_b h
WHERE EXISTS (SELECT 1 FROM history_versions a WHERE a.sha256=h.sha256);
