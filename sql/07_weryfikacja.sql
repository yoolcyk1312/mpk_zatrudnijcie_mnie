-- Uruchamiaj na A jako MPK_OWNER po imporcie i utworzeniu łącza DB Link MPK_B.
-- Oczekiwane: dwa rzędy mpk_nodes o zgodnym SHA-256; OVERLAP=0;
-- suma A+B zgodna z oczekiwanym GTFS w EXPECTED_COUNTS.
SELECT node_no, sha256, source_name FROM mpk_nodes ORDER BY node_no;

SELECT 'ROUTES' AS table_name,
       (SELECT COUNT(*) FROM routes) AS rows_a,
       (SELECT COUNT(*) FROM mpk_owner.routes@mpk_b) AS rows_b,
       (SELECT COUNT(*) FROM routes a JOIN mpk_owner.routes@mpk_b b
        ON b.route_id = a.route_id) AS overlap,
       (SELECT total_rows FROM expected_counts WHERE table_name='routes') AS gtfs_total
FROM dual
UNION ALL
SELECT 'TRIPS',
       (SELECT COUNT(*) FROM trips),
       (SELECT COUNT(*) FROM mpk_owner.trips@mpk_b),
       (SELECT COUNT(*) FROM trips a JOIN mpk_owner.trips@mpk_b b
        ON b.trip_id = a.trip_id),
       (SELECT total_rows FROM expected_counts WHERE table_name='trips')
FROM dual
UNION ALL
SELECT 'STOP_TIMES',
       (SELECT COUNT(*) FROM stop_times),
       (SELECT COUNT(*) FROM mpk_owner.stop_times@mpk_b),
       (SELECT COUNT(*) FROM stop_times a JOIN mpk_owner.stop_times@mpk_b b
        ON b.trip_id = a.trip_id AND b.stop_sequence = a.stop_sequence),
       (SELECT total_rows FROM expected_counts WHERE table_name='stop_times')
FROM dual;

-- Kopie słowników muszą być równe w obu kierunkach.
SELECT 'STOPS A_MINUS_B' AS check_name, COUNT(*) AS differences
FROM (SELECT stop_id, stop_name, stop_lat, stop_lon FROM stops
      MINUS SELECT stop_id, stop_name, stop_lat, stop_lon FROM mpk_owner.stops@mpk_b)
UNION ALL
SELECT 'STOPS B_MINUS_A', COUNT(*)
FROM (SELECT stop_id, stop_name, stop_lat, stop_lon FROM mpk_owner.stops@mpk_b
      MINUS SELECT stop_id, stop_name, stop_lat, stop_lon FROM stops)
UNION ALL
SELECT 'SERVICE_DAYS A_MINUS_B', COUNT(*)
FROM (SELECT service_id, service_date FROM service_days
      MINUS SELECT service_id, service_date FROM mpk_owner.service_days@mpk_b)
UNION ALL
SELECT 'SERVICE_DAYS B_MINUS_A', COUNT(*)
FROM (SELECT service_id, service_date FROM mpk_owner.service_days@mpk_b
      MINUS SELECT service_id, service_date FROM service_days);
