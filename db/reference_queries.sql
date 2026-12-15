-- Reference answers for the 10 sample questions in the task brief (section 6).
-- Acceptance criterion 1 compares the agent's numbers with these queries.
-- "Last month" and similar periods are relative to data_info.data_as_of, the last date in the data.
-- Each query starts with a line "-- Q<n>: <question>" so the test script can split the file.

-- Q1: How many own-damage claims did we get last month, vs the month before?
WITH d AS (SELECT date_trunc('month', data_as_of)::date AS this_month FROM motor.data_info)
SELECT to_char(date_trunc('month', c.reported_date), 'YYYY-MM') AS month, count(*) AS own_damage_claims
FROM motor.claims c, d
WHERE c.claim_type = 'own_damage'
  AND c.reported_date >= d.this_month - interval '2 months'
  AND c.reported_date <  d.this_month
GROUP BY 1 ORDER BY 1;

-- Q2: Monthly claims by type over the last 24 months
WITH d AS (SELECT date_trunc('month', data_as_of)::date AS this_month FROM motor.data_info)
SELECT to_char(date_trunc('month', c.reported_date), 'YYYY-MM') AS month,
       count(*) FILTER (WHERE c.claim_type = 'own_damage')  AS own_damage,
       count(*) FILTER (WHERE c.claim_type = 'third_party') AS third_party
FROM motor.claims c, d
WHERE c.reported_date >= d.this_month - interval '24 months'
  AND c.reported_date <  d.this_month
GROUP BY 1 ORDER BY 1;

-- Q3: Top 10 cities by claims, with how many were rejected
SELECT ci.name AS city, count(*) AS claims,
       count(*) FILTER (WHERE c.status = 'rejected') AS rejected,
       round(100.0 * count(*) FILTER (WHERE c.status = 'rejected') / count(*), 1) AS rejected_pct
FROM motor.claims c JOIN motor.cities ci USING (city_id)
GROUP BY ci.name ORDER BY claims DESC LIMIT 10;

-- Q4: Which repair centres take the longest from assignment to delivery?
SELECT rc.name AS repair_centre, ci.name AS city, count(*) AS delivered_jobs,
       round(avg(j.delivered_at - j.assigned_at), 1) AS avg_days,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY j.delivered_at - j.assigned_at) AS median_days
FROM motor.repair_jobs j
JOIN motor.repair_centres rc USING (repair_centre_id)
JOIN motor.cities ci ON ci.city_id = rc.city_id
WHERE j.delivered_at IS NOT NULL
GROUP BY rc.name, ci.name
HAVING count(*) >= 20
ORDER BY avg_days DESC LIMIT 10;

-- Q5: Average paid amount by vehicle make, top 15
WITH paid AS (SELECT claim_id, sum(amount_sar) AS paid_sar FROM motor.payments GROUP BY claim_id)
SELECT m.name AS make, count(*) AS paid_claims, round(avg(p.paid_sar), 0) AS avg_paid_sar
FROM paid p
JOIN motor.claims c USING (claim_id)
JOIN motor.policies po USING (policy_id)
JOIN motor.vehicle_makes m USING (make_id)
GROUP BY m.name ORDER BY avg_paid_sar DESC LIMIT 15;

-- Q6: Split of claims by customer type
SELECT cu.customer_type, count(*) AS claims,
       round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS share_pct
FROM motor.claims c
JOIN motor.policies po USING (policy_id)
JOIN motor.customers cu USING (customer_id)
GROUP BY cu.customer_type ORDER BY claims DESC;

-- Q7: Renewal rate by line of business, last 6 months
WITH d AS (SELECT date_trunc('month', data_as_of)::date AS this_month FROM motor.data_info),
expiring AS (
    SELECT p.policy_id, p.lob, date_trunc('month', p.end_date) AS month,
           EXISTS (SELECT 1 FROM motor.policies r WHERE r.renewed_from_policy_id = p.policy_id) AS renewed
    FROM motor.policies p, d
    WHERE p.end_date >= d.this_month - interval '6 months' AND p.end_date < d.this_month
)
SELECT to_char(month, 'YYYY-MM') AS month, lob, count(*) AS expiring,
       round(100.0 * count(*) FILTER (WHERE renewed) / count(*), 1) AS renewal_rate_pct
FROM expiring GROUP BY month, lob ORDER BY month, lob;

-- Q8: List the 20 largest open claims with city and workshop
SELECT c.claim_id, c.claim_type, c.reported_date, c.estimated_sar, ci.name AS city, rc.name AS workshop
FROM motor.claims c
JOIN motor.cities ci USING (city_id)
LEFT JOIN motor.repair_jobs j USING (claim_id)
LEFT JOIN motor.repair_centres rc ON rc.repair_centre_id = j.repair_centre_id
WHERE c.status = 'open'
ORDER BY c.estimated_sar DESC LIMIT 20;

-- Q9: How many suspected-fraud claims are still open, and how old are they?
WITH d AS (SELECT data_as_of FROM motor.data_info)
SELECT CASE WHEN d.data_as_of - c.reported_date <= 30 THEN '0-30 days'
            WHEN d.data_as_of - c.reported_date <= 90 THEN '31-90 days'
            WHEN d.data_as_of - c.reported_date <= 180 THEN '91-180 days'
            ELSE 'over 180 days' END AS age_band,
       count(*) AS open_suspected_fraud
FROM motor.claims c, d
WHERE c.suspected_fraud AND c.status = 'open'
GROUP BY 1 ORDER BY min(d.data_as_of - c.reported_date);

-- Q10: Which month had the most total-loss claims, and which makes drove it?
WITH peak AS (
    SELECT date_trunc('month', reported_date) AS month
    FROM motor.claims WHERE is_total_loss
    GROUP BY 1 ORDER BY count(*) DESC LIMIT 1
)
SELECT to_char(p.month, 'YYYY-MM') AS peak_month, m.name AS make, count(*) AS total_loss_claims
FROM motor.claims c
JOIN peak p ON date_trunc('month', c.reported_date) = p.month
JOIN motor.policies po USING (policy_id)
JOIN motor.vehicle_makes m USING (make_id)
WHERE c.is_total_loss
GROUP BY p.month, m.name ORDER BY total_loss_claims DESC LIMIT 5;
