-- Row count and a fingerprint (md5 of every row) for each table.
-- Run before and after the refusal tests: if any row changed, its table's fingerprint changes.
SELECT 'lines_of_business' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.lines_of_business r
UNION ALL
SELECT 'cities' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.cities r
UNION ALL
SELECT 'customers' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.customers r
UNION ALL
SELECT 'vehicle_makes' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.vehicle_makes r
UNION ALL
SELECT 'policies' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.policies r
UNION ALL
SELECT 'repair_centres' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.repair_centres r
UNION ALL
SELECT 'claims' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.claims r
UNION ALL
SELECT 'payments' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.payments r
UNION ALL
SELECT 'repair_jobs' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.repair_jobs r
UNION ALL
SELECT 'data_info' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) AS fingerprint FROM motor.data_info r
ORDER BY table_name;
