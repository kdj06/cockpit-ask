"""Generate the synthetic motor-insurance data and load it into Postgres.

Usage:
    python generate.py --dsn "postgresql://postgres@localhost/cockpit" [--scale 0.1] [--as-of 2026-12-13] [--seed 42]

Recreates the `motor` schema from schema.sql and loads every table with COPY. Monthly claim
volumes follow the cockpit prototype (Dec 2024 to Nov 2026) times --scale. A fixed seed gives
the same data on every run. Customers have no names or identity numbers.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import psycopg

HERE = Path(__file__).resolve().parent
DAY = np.timedelta64(1, "D")

# Monthly volumes from the cockpit prototype, Dec 2024 .. Nov 2026 (24 months).
MONTHS = [f"{y}-{m:02d}" for y, m in [(2024, 12)] + [(2025, mm) for mm in range(1, 13)] + [(2026, mm) for mm in range(1, 12)]]
OD_PER_MONTH = [8736, 8022, 7296, 6861, 7734, 8467, 6730, 7287, 7311, 8738, 9093, 9145,
                9435, 9509, 9389, 8524, 10863, 9916, 10634, 10058, 10545, 12288, 11273, 9353]
TP_PER_MONTH = [28027, 24640, 23099, 22414, 23235, 25761, 19602, 21481, 23906, 27984, 28052, 28436,
                27878, 33692, 32568, 28372, 33264, 32531, 31176, 31561, 34309, 41755, 46511, 34823]
TOTAL_LOSS_PER_MONTH = [322, 362, 316, 295, 469, 606, 485, 610, 521, 539, 679, 617,
                        802, 615, 610, 654, 856, 571, 848, 720, 739, 853, 757, 596]

LOBS = [("CO", "Shamel comprehensive"), ("CP", "Shamel comprehensive (aggregators)"), ("TP", "Third-party liability")]

CITIES = [  # name, region, weight
    ("Riyadh", "Riyadh Region", 30), ("Jeddah", "Makkah Region", 18), ("Makkah", "Makkah Region", 7),
    ("Madinah", "Madinah Region", 5), ("Dammam", "Eastern Province", 7), ("Khobar", "Eastern Province", 4),
    ("Al Ahsa", "Eastern Province", 3), ("Jubail", "Eastern Province", 2), ("Qatif", "Eastern Province", 1.5),
    ("Taif", "Makkah Region", 3), ("Tabuk", "Tabuk Region", 3), ("Buraydah", "Qassim Region", 3),
    ("Abha", "Asir Region", 3), ("Khamis Mushait", "Asir Region", 2.5), ("Hail", "Hail Region", 2),
    ("Jazan", "Jazan Region", 2), ("Najran", "Najran Region", 1.5), ("Yanbu", "Madinah Region", 1.5),
    ("Al Kharj", "Riyadh Region", 1.5), ("Sakaka", "Al Jouf Region", 1),
]
# Own-damage rejection rate multiplier per city (some cities reject more).
CITY_REJECT = {"Jeddah": 1.35, "Makkah": 1.2, "Jazan": 1.5, "Najran": 1.4, "Riyadh": 0.9, "Khobar": 0.8, "Tabuk": 1.15}

MAKES = [  # name, segment, weight, average own-damage repair cost multiplier
    ("Toyota", "mass", 24, 1.0), ("Hyundai", "mass", 16, 0.9), ("Nissan", "mass", 9, 0.95), ("Kia", "mass", 7, 0.9),
    ("Chevrolet", "mass", 5, 1.05), ("Ford", "mass", 5, 1.1), ("Lexus", "luxury", 4, 2.1), ("GMC", "premium", 4, 1.5),
    ("Mazda", "mass", 3.5, 0.95), ("Honda", "mass", 3.5, 1.0), ("Mitsubishi", "mass", 3, 0.9), ("Isuzu", "commercial", 2, 1.1),
    ("Mercedes-Benz", "luxury", 2.5, 2.6), ("BMW", "luxury", 2, 2.4), ("Changan", "mass", 3, 0.8), ("Geely", "mass", 2.5, 0.8),
    ("MG", "mass", 3, 0.75), ("Chery", "mass", 2, 0.75), ("Jeep", "premium", 1.5, 1.6), ("Dodge", "premium", 1.5, 1.5),
    ("Audi", "luxury", 1, 2.2), ("Land Rover", "luxury", 1, 2.9), ("Suzuki", "mass", 1.5, 0.7), ("Renault", "mass", 1, 0.85),
]

REJECTION_REASONS = [("Driver not licensed for the vehicle", 22), ("Policy not in force on accident date", 18),
                     ("Damage not consistent with the accident", 16), ("Late notification", 12),
                     ("Excluded use (commercial or racing)", 9), ("Missing documents", 14), ("Fraud confirmed", 9)]
WORKSHOP_WORDS = ["Al Noor", "Al Fajr", "Al Waha", "Al Rawabi", "Al Masa", "Al Safwa", "Al Bayan", "Al Jazeera",
                  "Al Qimma", "Al Yamama", "Al Bustan", "Al Hilal", "Al Majd", "Al Riyada", "Al Tamayoz", "Al Itqan"]

CITY_WEIGHTS = [c[2] for c in CITIES]
MAKE_WEIGHTS = [m[2] for m in MAKES]
MAKE_COST = np.array([m[3] for m in MAKES])
LOB_CODES = np.array(["CO", "CP", "TP"])  # policies store the index: 0 CO, 1 CP, 2 TP
RENEWAL_RATE = np.array([0.74, 0.52, 0.61])  # base rate per LOB index
TABLE_ORDER = ["lines_of_business", "cities", "customers", "vehicle_makes", "policies",
               "repair_centres", "claims", "payments", "repair_jobs"]
INDEXES = ["claims (reported_date)", "claims (policy_id)", "claims (city_id)", "payments (claim_id)",
           "repair_jobs (claim_id)", "repair_jobs (repair_centre_id)", "policies (end_date)",
           "policies (renewed_from_policy_id)"]


def month_start(month: str) -> np.datetime64:
    return np.datetime64(month + "-01")


def month_end(month: str) -> np.datetime64:
    """First day of the next month (exclusive end)."""
    return (np.datetime64(month, "M") + np.timedelta64(1, "M")).astype("datetime64[D]")


def pick(rng, weights, size):
    """Random indexes into `weights`, drawn in proportion to the weights."""
    w = np.asarray(weights, dtype=float)
    return rng.choice(len(w), size=size, p=w / w.sum())


def months_covered(as_of):
    """The prototype's months plus any later month up to as_of, and the share of each month covered."""
    months = list(MONTHS)
    month = np.datetime64(MONTHS[-1], "M") + np.timedelta64(1, "M")
    while month.astype("datetime64[D]") <= as_of:
        months.append(str(month))
        month += np.timedelta64(1, "M")
    shares = []
    for m in months:
        first, end = month_start(m), month_end(m)
        covered_until = min(end, as_of + DAY)
        shares.append(max(0, (covered_until - first) / DAY) / ((end - first) / DAY))
    return months, shares


def monthly_volume(series, i):
    """Months after the prototype's last one reuse its volume."""
    return series[min(i, len(series) - 1)]


def concat(parts):
    return {key: np.concatenate([p[key] for p in parts]) for key in parts[0]}


def make_customers(rng, n):
    type_index = np.sort(pick(rng, [93, 6, 1], n))  # sorted, so each type is one range of ids
    types = np.array(["individual", "corporate", "government"])[type_index]
    bands = np.array(["18-24", "25-34", "35-44", "45-54", "55+"])[pick(rng, [14, 34, 26, 16, 10], n)]
    bands = np.where(types == "individual", bands, None)
    city = pick(rng, CITY_WEIGHTS, n)
    rows = [(i + 1, types[i], bands[i], int(city[i]) + 1) for i in range(n)]
    return rows, type_index, types, city


def new_policies(rng, n, start_from, start_until, lob_weights, type_ranges):
    """n new-business policies starting between the two dates."""
    lob = pick(rng, lob_weights, n)
    # Individuals hold 88% of policies, corporate fleets 10%, government 2%.
    holder_type = pick(rng, [88, 10, 2], n)
    first_id, last_id = type_ranges
    customer = rng.integers(first_id[holder_type], last_id[holder_type]) + 1
    make = pick(rng, MAKE_WEIGHTS, n)
    year = rng.integers(2012, 2027, n)
    start = start_from + rng.integers(0, int((start_until - start_from) / DAY), n) * DAY
    car_value = 60_000 * MAKE_COST[make] * rng.lognormal(0, 0.25, n)
    premium = np.where(lob == 2, rng.normal(900, 180, n).clip(450), car_value * np.where(lob == 0, 0.042, 0.036))
    return {"lob": lob, "customer": customer, "make": make, "year": year,
            "start": start.astype("datetime64[D]"), "premium": premium.round(2), "renews": np.full(n, -1)}


def add_renewals(rng, book, customer_types, as_of):
    """Renew policies that expire by as_of, generation by generation, and return the whole book.

    Renewal rates depend on the LOB, drift slightly over time, and are higher for corporate customers.
    """
    parts = [book]
    candidates = np.arange(len(book["lob"]))
    while len(candidates):
        everything = concat(parts)
        expiry = everything["start"][candidates] + 365 * DAY
        due = expiry <= as_of
        candidates, expiry = candidates[due], expiry[due]
        if not len(candidates):
            break
        lob = everything["lob"][candidates]
        months_since_start = ((expiry - np.datetime64("2024-12-01")) / DAY / 30.4).clip(0)
        rate = RENEWAL_RATE[lob] + 0.002 * months_since_start * np.where(lob == 1, 1.0, -0.5)
        rate = rate + np.where(customer_types[everything["customer"][candidates] - 1] == "corporate", 0.08, 0.0)
        renewed = rng.random(len(candidates)) < rate.clip(0.05, 0.95)
        old = candidates[renewed]
        parts.append({
            "lob": everything["lob"][old], "customer": everything["customer"][old],
            "make": everything["make"][old], "year": everything["year"][old],
            "start": expiry[renewed],
            "premium": (everything["premium"][old] * rng.normal(1.03, 0.04, len(old))).round(2),
            "renews": old,
        })
        next_id = len(everything["lob"])
        candidates = np.arange(next_id, next_id + len(old))
    return concat(parts)


def make_policies(rng, scale, months, shares, as_of, type_index, customer_types):
    type_ranges = (np.searchsorted(type_index, [0, 1, 2]), np.searchsorted(type_index, [0, 1, 2], side="right"))
    # The book in force at the start: about 1.25 million policies at full scale (TP 750k, CO 260k, CP 215k).
    parts = [new_policies(rng, int(1_250_000 * scale), np.datetime64("2023-12-01"), np.datetime64("2024-12-01"),
                          [21, 17, 62], type_ranges)]
    for month, share in zip(months, shares):
        n = int(38_000 * scale * share)
        if n:
            parts.append(new_policies(rng, n, month_start(month), min(month_end(month), as_of + DAY),
                                      [27, 25, 48], type_ranges))
    book = add_renewals(rng, concat(parts), customer_types, as_of)
    end = book["start"] + 365 * DAY
    rows = [(i + 1, LOB_CODES[book["lob"][i]], int(book["customer"][i]), int(book["make"][i]) + 1,
             int(book["year"][i]), str(book["start"][i]), str(end[i]), float(book["premium"][i]),
             int(book["renews"][i]) + 1 if book["renews"][i] >= 0 else None) for i in range(len(end))]
    return rows, book


def make_repair_centres(rng):
    rows, city, speed = [], [], []
    for ci, (city_name, _, weight) in enumerate(CITIES):
        count = max(1, int(round(weight / 3)))
        for j in range(count):
            word = WORKSHOP_WORDS[(ci * 3 + j) % len(WORKSHOP_WORDS)]
            number = f" {j + 1}" if count > 1 else ""
            rows.append((len(rows) + 1, f"{word} Auto Centre {city_name}{number}", ci + 1))
            city.append(ci)
            speed.append(rng.uniform(7, 30))  # typical days from receiving a car to handing it back
    speed = np.array(speed)
    # A few clearly slow workshops, so "which take longest" has a visible answer.
    for slow in rng.choice(len(rows), 4, replace=False):
        speed[slow] = rng.uniform(38, 52)
    return rows, np.array(city), speed


def draw_claims(rng, claim_type, n, pool, month, first, stop, n_total_loss, book, customer_city, as_of):
    """Attributes of n claims of one type reported in one month, as arrays."""
    own_damage = claim_type == "own_damage"
    policy = rng.choice(pool, n)
    reported = first + rng.integers(0, int((stop - first) / DAY), n) * DAY
    home_city = customer_city[book["customer"][policy] - 1]
    city = np.where(rng.random(n) < 0.85, home_city, pick(rng, CITY_WEIGHTS, n))
    make = book["make"][policy]

    total_loss = np.zeros(n, bool)
    if own_damage and n_total_loss:
        weight = np.ones(n)
        if month == "2026-04":  # an unusual spike driven by Toyota and Hyundai
            weight = weight * np.where(np.isin(make, [0, 1]), 3.0, 1.0)
        total_loss[rng.choice(n, min(n_total_loss, n), replace=False, p=weight / weight.sum())] = True

    city_reject = np.array([CITY_REJECT.get(c[0], 1.0) for c in CITIES])
    rejected = (rng.random(n) < (0.11 if own_damage else 0.04) * city_reject[city]) & ~total_loss
    fraud = rng.random(n) < (0.018 if own_damage else 0.006)
    rejected |= fraud & (rng.random(n) < 0.35)

    if own_damage:
        estimate = 9_000 * MAKE_COST[make] * rng.lognormal(0, 0.6, n)
        estimate = np.where(total_loss, 55_000 * MAKE_COST[make] * rng.lognormal(0, 0.3, n), estimate)
    else:
        estimate = 7_500 * rng.lognormal(0, 0.8, n)
        estimate = np.where(rng.random(n) < 0.01, estimate * 12, estimate)  # rare injury claims

    age = ((as_of - reported) / DAY).astype(int)
    handling_days = rng.gamma(2.0, 12 if own_damage else 18, n) + np.where(total_loss, 25, 0) + np.where(fraud, 60, 0)
    handling_days = np.where(rng.random(n) < 0.03, handling_days + rng.uniform(150, 400, n), handling_days)
    closed = handling_days < age
    return {
        "policy": policy, "reported": reported, "city": city, "total_loss": total_loss, "fraud": fraud,
        "estimate": estimate.round(2),
        "status": np.where(rejected & closed, "rejected", np.where(closed, "closed", "open")),
        "closed_on": reported + handling_days.astype(int) * DAY,
        "reason": pick(rng, [r[1] for r in REJECTION_REASONS], n),
        "no_reason": rng.random(n) < 0.3,
    }


def add_payments(rng, payments, claim_id, status, estimate, reported, closed_on, as_of):
    paid = estimate * (rng.uniform(0.8, 1.05) if status == "closed" else rng.uniform(0.0, 0.6))
    n_payments = 1 if paid < 15_000 else int(rng.integers(1, 4))
    last_day = closed_on if status == "closed" else as_of
    span = max(1, int((last_day - reported) / DAY))
    if paid >= 50:
        for amount in rng.dirichlet(np.ones(n_payments)) * paid:
            paid_on = reported + int(rng.integers(1, span + 1)) * DAY
            payments.append((len(payments) + 1, claim_id, str(paid_on), float(round(amount, 2))))


def add_repair_job(rng, jobs, claim_id, status, city, reported, centre_city, centre_speed, as_of):
    local = np.flatnonzero(centre_city == city)
    centre = int(rng.choice(local)) if len(local) and rng.random() < 0.9 else int(rng.integers(0, len(centre_city)))
    assigned = reported + int(rng.integers(1, 6)) * DAY
    received = assigned + int(rng.integers(0, 5)) * DAY
    delivered = received + int(max(2, rng.normal(centre_speed[centre], centre_speed[centre] * 0.25))) * DAY
    if assigned > as_of:
        return
    jobs.append((len(jobs) + 1, claim_id, centre + 1, str(assigned),
                 str(received) if received <= as_of else None,
                 str(delivered) if delivered <= as_of and status == "closed" else None))


def make_claims(rng, scale, months, shares, as_of, book, customer_city, centre_city, centre_speed):
    claims, payments, jobs = [], [], []
    policy_end = book["start"] + 365 * DAY
    for i, (month, share) in enumerate(zip(months, shares)):
        first, stop = month_start(month), min(month_end(month), as_of + DAY)
        if stop <= first:
            continue
        n_own_damage = int(round(monthly_volume(OD_PER_MONTH, i) * scale * share))
        n_third_party = int(round(monthly_volume(TP_PER_MONTH, i) * scale * share))
        n_total_loss = int(round(monthly_volume(TOTAL_LOSS_PER_MONTH, i) * scale * share))
        mid = first + (stop - first) // 2
        in_force = np.flatnonzero((book["start"] <= mid) & (policy_end > mid))
        shamel = in_force[book["lob"][in_force] < 2]  # own damage needs a Shamel policy (CO or CP)

        for claim_type, n, pool in (("own_damage", n_own_damage, shamel), ("third_party", n_third_party, in_force)):
            if n == 0:
                continue
            c = draw_claims(rng, claim_type, n, pool, month, first, stop, n_total_loss, book, customer_city, as_of)
            for k in range(n):
                claim_id = len(claims) + 1
                status = c["status"][k]
                reason = None
                if status == "rejected" and not c["no_reason"][k]:
                    reason = "Fraud confirmed" if c["fraud"][k] else REJECTION_REASONS[c["reason"][k]][0]
                claims.append((claim_id, int(c["policy"][k]) + 1, claim_type, str(c["reported"][k]),
                               int(c["city"][k]) + 1, status, str(c["closed_on"][k]) if status != "open" else None,
                               reason, bool(c["total_loss"][k]), bool(c["fraud"][k]), float(c["estimate"][k])))
                if status != "rejected":
                    add_payments(rng, payments, claim_id, status, c["estimate"][k], c["reported"][k],
                                 c["closed_on"][k], as_of)
                if claim_type == "own_damage" and status != "rejected" and not c["total_loss"][k]:
                    add_repair_job(rng, jobs, claim_id, status, c["city"][k], c["reported"][k],
                                   centre_city, centre_speed, as_of)
    return claims, payments, jobs


def build(scale: float, as_of: np.datetime64, seed: int) -> dict[str, list[tuple]]:
    """Every table's rows. The order of the steps matters: they share one random generator."""
    rng = np.random.default_rng(seed)
    months, shares = months_covered(as_of)
    customers, type_index, customer_types, customer_city = make_customers(rng, int(1_100_000 * scale))
    policies, book = make_policies(rng, scale, months, shares, as_of, type_index, customer_types)
    centres, centre_city, centre_speed = make_repair_centres(rng)
    claims, payments, jobs = make_claims(rng, scale, months, shares, as_of, book, customer_city,
                                         centre_city, centre_speed)
    return {
        "lines_of_business": list(LOBS),
        "cities": [(i + 1, c[0], c[1]) for i, c in enumerate(CITIES)],
        "customers": customers,
        "vehicle_makes": [(i + 1, m[0], m[1]) for i, m in enumerate(MAKES)],
        "policies": policies,
        "repair_centres": centres,
        "claims": claims,
        "payments": payments,
        "repair_jobs": jobs,
    }


def load(dsn: str, tables: dict[str, list[tuple]], as_of, scale, seed):
    with psycopg.connect(dsn) as conn:
        conn.execute((HERE / "schema.sql").read_text())
        conn.execute("SET search_path = motor")
        # Renewals point at earlier policies; drop that check while loading and add it back after.
        conn.execute("ALTER TABLE policies DROP CONSTRAINT policies_renewed_from_policy_id_fkey")
        for table in TABLE_ORDER:
            rows = tables[table]
            with conn.cursor().copy(f"COPY {table} FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(row)
            print(f"{table:<18} {len(rows):>9,} rows")
        conn.execute("ALTER TABLE policies ADD CONSTRAINT policies_renewed_from_policy_id_fkey "
                     "FOREIGN KEY (renewed_from_policy_id) REFERENCES policies")
        conn.execute("INSERT INTO data_info VALUES (%s, now(), %s, %s)", (str(as_of), scale, seed))
        for index in INDEXES:
            conn.execute(f"CREATE INDEX ON {index}")
        conn.commit()
        conn.autocommit = True
        conn.execute("ANALYZE")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dsn", required=True, help="Postgres connection string for an owner/superuser account")
    parser.add_argument("--scale", type=float, default=0.1, help="share of real-size volumes (default 0.1)")
    parser.add_argument("--as-of", default="2026-12-13", help="last date of data (default 2026-12-13)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    as_of = np.datetime64(args.as_of)
    load(args.dsn, build(args.scale, as_of, args.seed), as_of, args.scale, args.seed)


if __name__ == "__main__":
    main()
