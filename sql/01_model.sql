CREATE TYPE mpk_stop_t AS OBJECT (
    stop_id VARCHAR2(128 CHAR),
    stop_name VARCHAR2(256 CHAR),
    stop_lat NUMBER,
    stop_lon NUMBER
);

CREATE TABLE feed_info (
    snapshot_id NUMBER PRIMARY KEY CHECK (snapshot_id = 1),
    sha256 CHAR(64) NOT NULL,
    node_no NUMBER NOT NULL CHECK (node_no IN (0, 1)),
    source_name VARCHAR2(512 CHAR) NOT NULL
);
CREATE TABLE stops (
    stop_id VARCHAR2(128 CHAR) PRIMARY KEY,
    stop_name VARCHAR2(256 CHAR) NOT NULL,
    stop_lat NUMBER,
    stop_lon NUMBER
);
CREATE TABLE service_days (
    service_id VARCHAR2(128 CHAR) NOT NULL,
    service_date DATE NOT NULL,
    PRIMARY KEY (service_id, service_date)
);
CREATE TABLE routes (
    route_id VARCHAR2(128 CHAR) PRIMARY KEY,
    route_short_name VARCHAR2(128 CHAR),
    route_long_name VARCHAR2(256 CHAR),
    route_type NUMBER NOT NULL
);
CREATE TABLE trips (
    trip_id VARCHAR2(128 CHAR) PRIMARY KEY,
    route_id VARCHAR2(128 CHAR) NOT NULL REFERENCES routes(route_id),
    service_id VARCHAR2(128 CHAR) NOT NULL,
    trip_headsign VARCHAR2(256 CHAR)
);
CREATE TABLE stop_times (
    trip_id VARCHAR2(128 CHAR) REFERENCES trips(trip_id),
    stop_sequence NUMBER,
    stop_id VARCHAR2(128 CHAR) NOT NULL REFERENCES stops(stop_id),
    departure_seconds NUMBER CHECK (departure_seconds >= 0),
    PRIMARY KEY (trip_id, stop_sequence)
);
CREATE INDEX trips_route_ix ON trips(route_id);
CREATE INDEX stop_times_stop_ix ON stop_times(stop_id, departure_seconds);
CREATE TABLE expected_counts (
    table_name VARCHAR2(30 CHAR) PRIMARY KEY,
    total_rows NUMBER NOT NULL CHECK (total_rows > 0)
);

CREATE TABLE route_history (
    sha256 CHAR(64) NOT NULL,
    source_name VARCHAR2(512 CHAR) NOT NULL,
    service_day DATE NOT NULL,
    route_id VARCHAR2(128 CHAR) NOT NULL,
    line_name VARCHAR2(128 CHAR) NOT NULL,
    trip_count NUMBER NOT NULL CHECK (trip_count > 0),
    PRIMARY KEY (sha256, service_day, route_id)
);
CREATE TABLE history_versions (
    sha256 CHAR(64) PRIMARY KEY
);
CREATE TABLE mpk_vehicle_pos (
    vehicle_id VARCHAR2(64 CHAR) NOT NULL,
    observed_utc TIMESTAMP NOT NULL,
    line_name VARCHAR2(128 CHAR),
    latitude NUMBER,
    longitude NUMBER,
    PRIMARY KEY (vehicle_id, observed_utc)
);
CREATE TABLE mpk_tx_probe (
    run_id VARCHAR2(32 CHAR) PRIMARY KEY
);
CREATE INDEX stops_name_ix ON stops(LOWER(TRIM(stop_name)));
CREATE INDEX service_days_date_ix ON service_days(service_date, service_id);
