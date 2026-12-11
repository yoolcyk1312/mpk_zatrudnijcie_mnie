-- Jednorazowe kopiowanie migawki z B do A podczas importu; nie jest to CDC
-- ani replikacja ciągła. Operację wykonuje importer w transakcji węzła A.
INSERT INTO stops (stop_id, stop_name, stop_lat, stop_lon)
SELECT stop_id, stop_name, stop_lat, stop_lon FROM mpk_owner.stops@mpk_b;

INSERT INTO service_days (service_id, service_date)
SELECT service_id, service_date FROM mpk_owner.service_days@mpk_b;
