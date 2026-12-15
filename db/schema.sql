-- Cockpit "Ask your data" PoC: dummy motor-insurance database.
-- All data is synthetic. No names, phone numbers, ID numbers or other personal data.

DROP SCHEMA IF EXISTS motor CASCADE;
CREATE SCHEMA motor;
COMMENT ON SCHEMA motor IS 'Synthetic motor-insurance data for the cockpit Ask your data proof of concept.';
SET search_path = motor;

CREATE TABLE lines_of_business (
    lob   text PRIMARY KEY,
    name  text NOT NULL
);
COMMENT ON TABLE  lines_of_business IS 'Motor products (lines of business).';
COMMENT ON COLUMN lines_of_business.lob  IS 'Code: CO = Shamel comprehensive, CP = Shamel comprehensive sold mainly through online aggregators, TP = third-party liability only.';
COMMENT ON COLUMN lines_of_business.name IS 'Product name shown to users.';

CREATE TABLE cities (
    city_id  int  PRIMARY KEY,
    name     text NOT NULL UNIQUE,
    region   text NOT NULL
);
COMMENT ON TABLE  cities IS 'Saudi cities used for customers, claims and repair centres.';
COMMENT ON COLUMN cities.name   IS 'City name in English, e.g. Riyadh, Jeddah, Dammam.';
COMMENT ON COLUMN cities.region IS 'Administrative region, e.g. Riyadh Region, Makkah Region, Eastern Province.';

CREATE TABLE customers (
    customer_id    int  PRIMARY KEY,
    customer_type  text NOT NULL CHECK (customer_type IN ('individual','corporate','government')),
    age_band       text,
    city_id        int  NOT NULL REFERENCES cities
);
COMMENT ON TABLE  customers IS 'Policyholders. Synthetic: no names or identity numbers.';
COMMENT ON COLUMN customers.customer_type IS 'individual, corporate (company fleets) or government.';
COMMENT ON COLUMN customers.age_band      IS 'Age band for individuals (18-24, 25-34, 35-44, 45-54, 55+); empty for corporate and government.';
COMMENT ON COLUMN customers.city_id       IS 'Customer''s home city.';

CREATE TABLE vehicle_makes (
    make_id  int  PRIMARY KEY,
    name     text NOT NULL UNIQUE,
    segment  text NOT NULL CHECK (segment IN ('mass','premium','luxury','commercial'))
);
COMMENT ON TABLE  vehicle_makes IS 'Vehicle makes (brands).';
COMMENT ON COLUMN vehicle_makes.name    IS 'Make name, e.g. Toyota, Hyundai, Nissan.';
COMMENT ON COLUMN vehicle_makes.segment IS 'mass, premium, luxury or commercial.';

CREATE TABLE policies (
    policy_id               int     PRIMARY KEY,
    lob                     text    NOT NULL REFERENCES lines_of_business,
    customer_id             int     NOT NULL REFERENCES customers,
    make_id                 int     NOT NULL REFERENCES vehicle_makes,
    vehicle_year            int     NOT NULL,
    start_date              date    NOT NULL,
    end_date                date    NOT NULL,
    premium_sar             numeric(12,2) NOT NULL,
    renewed_from_policy_id  int     REFERENCES policies
);
COMMENT ON TABLE  policies IS 'One row per policy year. A renewal is a new row whose renewed_from_policy_id points to the policy it renews.';
COMMENT ON COLUMN policies.lob          IS 'Line of business code: CO, CP or TP (see lines_of_business).';
COMMENT ON COLUMN policies.start_date   IS 'First day of cover.';
COMMENT ON COLUMN policies.end_date     IS 'Expiry date (start_date plus one year). A policy is due for renewal on its end_date.';
COMMENT ON COLUMN policies.premium_sar  IS 'Written premium in Saudi riyals.';
COMMENT ON COLUMN policies.renewed_from_policy_id IS 'The earlier policy this one renews; empty for new business. Renewal rate for policies expiring in a period = expired policies that have a renewal row / all policies expiring in that period.';

CREATE TABLE repair_centres (
    repair_centre_id  int  PRIMARY KEY,
    name              text NOT NULL UNIQUE,
    city_id           int  NOT NULL REFERENCES cities
);
COMMENT ON TABLE  repair_centres IS 'Workshops (repair centres) that repair cars for own-damage claims.';

CREATE TABLE claims (
    claim_id          int     PRIMARY KEY,
    policy_id         int     NOT NULL REFERENCES policies,
    claim_type        text    NOT NULL CHECK (claim_type IN ('own_damage','third_party')),
    reported_date     date    NOT NULL,
    city_id           int     NOT NULL REFERENCES cities,
    status            text    NOT NULL CHECK (status IN ('open','closed','rejected')),
    closed_date       date,
    rejection_reason  text,
    is_total_loss     boolean NOT NULL DEFAULT false,
    suspected_fraud   boolean NOT NULL DEFAULT false,
    estimated_sar     numeric(12,2) NOT NULL
);
COMMENT ON TABLE  claims IS 'Motor claims. Own-damage claims come from Shamel policies (CO, CP); third-party claims can come from any policy.';
COMMENT ON COLUMN claims.claim_type       IS 'own_damage (damage to the insured car) or third_party (liability to others).';
COMMENT ON COLUMN claims.reported_date    IS 'Date the claim was reported. Use this for "claims we got" in a period.';
COMMENT ON COLUMN claims.city_id          IS 'City where the accident happened.';
COMMENT ON COLUMN claims.status           IS 'open (still being handled), closed (settled) or rejected (declined).';
COMMENT ON COLUMN claims.closed_date      IS 'Date the claim was closed or rejected; empty while open.';
COMMENT ON COLUMN claims.rejection_reason IS 'Why a rejected claim was declined; empty when no reason was recorded or the claim was not rejected.';
COMMENT ON COLUMN claims.is_total_loss    IS 'true when the car was declared a total loss (not worth repairing).';
COMMENT ON COLUMN claims.suspected_fraud  IS 'true when the claim was flagged as suspected fraud.';
COMMENT ON COLUMN claims.estimated_sar    IS 'Current estimated cost of the claim in Saudi riyals (the claim''s size). Use for largest claims.';

CREATE TABLE payments (
    payment_id  int     PRIMARY KEY,
    claim_id    int     NOT NULL REFERENCES claims,
    paid_date   date    NOT NULL,
    amount_sar  numeric(12,2) NOT NULL
);
COMMENT ON TABLE  payments IS 'Payments made on claims. A claim can have several payments; paid amount of a claim = sum of its payments.';

CREATE TABLE repair_jobs (
    job_id            int  PRIMARY KEY,
    claim_id          int  NOT NULL REFERENCES claims,
    repair_centre_id  int  NOT NULL REFERENCES repair_centres,
    assigned_at       date NOT NULL,
    received_at       date,
    delivered_at      date
);
COMMENT ON TABLE  repair_jobs IS 'A car sent to a repair centre for an own-damage claim.';
COMMENT ON COLUMN repair_jobs.assigned_at  IS 'Date the claim was assigned to the repair centre.';
COMMENT ON COLUMN repair_jobs.received_at  IS 'Date the repair centre received the car; empty if not yet received.';
COMMENT ON COLUMN repair_jobs.delivered_at IS 'Date the repaired car was handed back; empty while the repair is in progress. Days from assignment to delivery = delivered_at - assigned_at.';

CREATE TABLE data_info (
    data_as_of    date        NOT NULL,
    generated_at  timestamptz NOT NULL,
    scale         numeric     NOT NULL,
    seed          int         NOT NULL
);
COMMENT ON TABLE data_info IS 'One row: the date the data runs up to (data_as_of) and how it was generated.';
