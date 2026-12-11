INSERT INTO route_history (sha256, source_name, service_day, route_id, line_name, trip_count)
SELECT f.sha256, f.source_name, d.service_date, r.route_id,
       COALESCE(r.route_short_name, r.route_id), SUM(c.trip_count)
FROM (SELECT route_id, service_id, COUNT(*) AS trip_count
      FROM trips GROUP BY route_id, service_id) c
JOIN routes r ON r.route_id = c.route_id
JOIN service_days d ON d.service_id = c.service_id
CROSS JOIN feed_info f
GROUP BY f.sha256, f.source_name, d.service_date, r.route_id,
         COALESCE(r.route_short_name, r.route_id);
