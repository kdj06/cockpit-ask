"""Generate the synthetic motor-insurance data and load it into Postgres.

Usage:
    python generate.py --dsn "postgresql://postgres@localhost/cockpit" [--scale 0.1] [--as-of 2026-12-13] [--seed 42]

The script recreates the `motor` schema from schema.sql, then loads every table with COPY.
Monthly claim volumes follow the cockpit prototype's figures (Dec 2024 to Nov 2026) times --scale.
Everything is synthetic: customers have no names or identity numbers.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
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


def month_start(m: str) -> np.datetime64:
    return np.datetime64(m + "-01")


def month_end(m: str) -> np.datetime64:  # exclusive
    return (np.datetime64(m, "M") + np.timedelta64(1, "M")).astype("datetime64[D]")


def pick(rng, weights, size):
    w = np.asarray(weights, dtype=float)
    return rng.choice(len(w), size=size, p=w / w.sum())


def build(scale: float, as_of: np.datetime64, seed: int) -> dict[str, list[tuple]]:
    rng = np.random.default_rng(seed)
    city_w = [c[2] for c in CITIES]
    make_w = [m[2] for m in MAKES]
    n_city = len(CITIES)

    # Months covered: the 24 prototype months plus the partial month up to as_of.
    months = list(MONTHS)
    m = np.datetime64(MONTHS[-1], "M") + np.timedelta64(1, "M")
    while m.astype("datetime64[D]") <= as_of:
        months.append(str(m))
        m += np.timedelta64(1, "M")
    def vol(series, i):
        if i < len(series):
            return series[i]
        return series[-1]  # later months reuse the last month's volume
    month_frac = []
    for mm in months:
        s, e = month_start(mm), month_end(mm)
        cut = min(e, as_of + DAY)
        month_frac.append(max(0, (cut - s) / DAY) / ((e - s) / DAY))

    # ---------- customers ----------
    n_cust = int(1_100_000 * scale)
    ctype = np.sort(pick(rng, [93, 6, 1], n_cust))  # sorted, so each type is one id range
    types = np.array(["individual", "corporate", "government"])[ctype]
    bands = np.array(["18-24", "25-34", "35-44", "45-54", "55+"])[pick(rng, [14, 34, 26, 16, 10], n_cust)]
    bands = np.where(types == "individual", bands, None)
    cust_city = pick(rng, city_w, n_cust)
    customers = [(i + 1, types[i], bands[i], int(cust_city[i]) + 1) for i in range(n_cust)]

    # ---------- policies: an initial book, renewals on expiry, and new business each month ----------
    pol = {k: [] for k in ("lob", "cust", "make", "year", "start", "prem", "prev")}

    def add_policies(lob, cust, make, year, start, prem, prev):
        for k, v in zip(pol, (lob, cust, make, year, start, prem, prev)):
            pol[k].append(np.asarray(v))

    type_lo = np.searchsorted(ctype, [0, 1, 2]); type_hi = np.searchsorted(ctype, [0, 1, 2], side="right")

    def new_book(n, start_lo, start_hi, lob_w):
        lob = pick(rng, lob_w, n)  # 0 CO, 1 CP, 2 TP
        # Policies by customer type: individuals 88%, corporate fleets 10%, government 2%.
        pt = pick(rng, [88, 10, 2], n)
        cust = rng.integers(type_lo[pt], type_hi[pt]) + 1
        make = pick(rng, make_w, n)
        year = rng.integers(2012, 2027, n)
        span = int((start_hi - start_lo) / DAY)
        start = start_lo + rng.integers(0, span, n) * DAY
        value = 60_000 * np.array([m[3] for m in MAKES])[make] * rng.lognormal(0, 0.25, n)
        prem = np.where(lob == 2, rng.normal(900, 180, n).clip(450), value * np.where(lob == 0, 0.042, 0.036))
        add_policies(lob, cust, make, year, start, prem.round(2), np.full(n, -1))

    book_start = np.datetime64("2023-12-01")
    # In force at the start: about 1.25 million policies at full scale (prototype: TP 750k, CO 260k, CP 215k).
    new_book(int(1_250_000 * scale), book_start, np.datetime64("2024-12-01"), [21, 17, 62])
    for i, mm in enumerate(months):
        n_new = int(38_000 * scale * month_frac[i])
        if n_new:
            new_book(n_new, month_start(mm), min(month_end(mm), as_of + DAY), [27, 25, 48])

    lob = np.concatenate(pol["lob"]); cust = np.concatenate(pol["cust"]); make = np.concatenate(pol["make"])
    year = np.concatenate(pol["year"]); start = np.concatenate(pol["start"]).astype("datetime64[D]")
    prem = np.concatenate(pol["prem"]); prev = np.concatenate(pol["prev"])

    # Renewals: walk forward in start order; each policy that expires on or before as_of may renew.
    # Base renewal rates by LOB, drifting slightly over time; corporate customers renew more.
    base_rate = np.array([0.74, 0.52, 0.61])
    cust_types = np.array([c[1] for c in customers])
    chunks_lob, chunks_cust, chunks_make, chunks_year, chunks_start, chunks_prem, chunks_prev = [lob], [cust], [make], [year], [start], [prem], [prev]
    frontier = np.arange(len(lob))
    next_id = len(lob)
    while len(frontier):
        f_start = np.concatenate(chunks_start)[frontier]
        f_end = f_start + 365 * DAY
        due = f_end <= as_of
        frontier = frontier[due]; f_end = f_end[due]
        if not len(frontier):
            break
        all_lob = np.concatenate(chunks_lob); all_cust = np.concatenate(chunks_cust)
        all_make = np.concatenate(chunks_make); all_year = np.concatenate(chunks_year); all_prem = np.concatenate(chunks_prem)
        fl = all_lob[frontier]
        months_in = ((f_end - np.datetime64("2024-12-01")) / DAY / 30.4).clip(0)
        p = base_rate[fl] + 0.002 * months_in * np.where(fl == 1, 1.0, -0.5)
        p = p + np.where(cust_types[all_cust[frontier] - 1] == "corporate", 0.08, 0.0)
        renew = rng.random(len(frontier)) < p.clip(0.05, 0.95)
        src = frontier[renew]
        n = len(src)
        chunks_lob.append(all_lob[src]); chunks_cust.append(all_cust[src]); chunks_make.append(all_make[src])
        chunks_year.append(all_year[src]); chunks_start.append(f_end[renew])
        chunks_prem.append((all_prem[src] * rng.normal(1.03, 0.04, n)).round(2)); chunks_prev.append(src)
        frontier = np.arange(next_id, next_id + n)
        next_id += n

    lob = np.concatenate(chunks_lob); cust = np.concatenate(chunks_cust); make = np.concatenate(chunks_make)
    year = np.concatenate(chunks_year); start = np.concatenate(chunks_start); prem = np.concatenate(chunks_prem)
    prev = np.concatenate(chunks_prev)
    end = start + 365 * DAY
    n_pol = len(lob)
    lob_codes = np.array(["CO", "CP", "TP"])
    policies = [(i + 1, lob_codes[lob[i]], int(cust[i]), int(make[i]) + 1, int(year[i]), str(start[i]), str(end[i]),
                 float(prem[i]), (int(prev[i]) + 1) if prev[i] >= 0 else None) for i in range(n_pol)]

    # ---------- repair centres ----------
    centres, centre_city, centre_speed = [], [], []
    cid = 0
    for ci, (cname, _, w) in enumerate(CITIES):
        k = max(1, int(round(w / 3)))
        for j in range(k):
            word = WORKSHOP_WORDS[(ci * 3 + j) % len(WORKSHOP_WORDS)]
            cid += 1
            centres.append((cid, f"{word} Auto Centre {cname}" + (f" {j + 1}" if k > 1 else ""), ci + 1))
            centre_city.append(ci)
            centre_speed.append(rng.uniform(7, 30))  # typical days from receiving the car to delivery
    centre_city = np.array(centre_city); centre_speed = np.array(centre_speed)
    # A few clearly slow workshops so "which take longest" has a visible answer.
    for slow in rng.choice(len(centres), 4, replace=False):
        centre_speed[slow] = rng.uniform(38, 52)

    # ---------- claims, payments and repair jobs ----------
    claims, payments, jobs = [], [], []
    make_cost = np.array([m[3] for m in MAKES])
    reason_w = [r[1] for r in REJECTION_REASONS]
    city_rej = np.array([CITY_REJECT.get(c[0], 1.0) for c in CITIES])
    claim_id = pay_id = job_id = 0
    for i, mm in enumerate(months):
        ms, me = month_start(mm), min(month_end(mm), as_of + DAY)
        if me <= ms:
            continue
        frac = month_frac[i]
        n_od = int(round(vol(OD_PER_MONTH, i) * scale * frac))
        n_tp = int(round(vol(TP_PER_MONTH, i) * scale * frac))
        n_tl = int(round(vol(TOTAL_LOSS_PER_MONTH, i) * scale * frac))
        mid = ms + (me - ms) // 2
        in_force = np.flatnonzero((start <= mid) & (end > mid))
        od_pool = in_force[lob[in_force] < 2]
        for ctype_name, n in (("own_damage", n_od), ("third_party", n_tp)):
            if n == 0:
                continue
            pool = od_pool if ctype_name == "own_damage" else in_force
            pidx = rng.choice(pool, n)
            days = int((me - ms) / DAY)
            rep = ms + rng.integers(0, days, n) * DAY
            home = cust_city[cust[pidx] - 1]
            ccity = np.where(rng.random(n) < 0.85, home, pick(rng, city_w, n))
            mk = make[pidx]
            is_od = ctype_name == "own_damage"
            # Total loss: own damage only. In April 2026 Hyundai and Toyota drive an unusual spike.
            tl = np.zeros(n, bool)
            if is_od and n_tl:
                w = np.ones(n)
                if mm == "2026-04":
                    w = w * np.where(np.isin(mk, [0, 1]), 3.0, 1.0)
                tl[rng.choice(n, min(n_tl, n), replace=False, p=w / w.sum())] = True
            rej_p = (0.11 if is_od else 0.04) * city_rej[ccity]
            rejected = (rng.random(n) < rej_p) & ~tl
            fraud = rng.random(n) < (0.018 if is_od else 0.006)
            rejected |= fraud & (rng.random(n) < 0.35)
            if is_od:
                est = 9_000 * make_cost[mk] * rng.lognormal(0, 0.6, n)
                est = np.where(tl, 55_000 * make_cost[mk] * rng.lognormal(0, 0.3, n), est)
            else:
                est = 7_500 * rng.lognormal(0, 0.8, n)
                est = np.where(rng.random(n) < 0.01, est * 12, est)  # rare injury claims
            est = est.round(2)
            age = ((as_of - rep) / DAY).astype(int)
            handle = rng.gamma(2.0, 12 if is_od else 18, n) + np.where(tl, 25, 0) + np.where(fraud, 60, 0)
            handle = np.where(rng.random(n) < 0.03, handle + rng.uniform(150, 400, n), handle)  # a stuck tail
            closed = handle < age
            status = np.where(rejected & closed, "rejected", np.where(closed, "closed", "open"))
            close_d = rep + handle.astype(int) * DAY
            reason_idx = pick(rng, reason_w, n)
            no_reason = rng.random(n) < 0.3
            for k in range(n):
                claim_id += 1
                st = status[k]
                reason = None
                if st == "rejected" and not no_reason[k]:
                    reason = "Fraud confirmed" if fraud[k] else REJECTION_REASONS[reason_idx[k]][0]
                claims.append((claim_id, int(pidx[k]) + 1, ctype_name, str(rep[k]), int(ccity[k]) + 1, st,
                               str(close_d[k]) if st != "open" else None, reason, bool(tl[k]), bool(fraud[k]), float(est[k])))
                # payments
                if st != "rejected":
                    total = est[k] * (rng.uniform(0.8, 1.05) if st == "closed" else rng.uniform(0.0, 0.6))
                    n_pay = 1 if total < 15_000 else int(rng.integers(1, 4))
                    last = close_d[k] if st == "closed" else as_of
                    span = max(1, int((last - rep[k]) / DAY))
                    if total >= 50:
                        for part in rng.dirichlet(np.ones(n_pay)) * total:
                            pay_id += 1
                            payments.append((pay_id, claim_id, str(rep[k] + int(rng.integers(1, span + 1)) * DAY), float(round(part, 2))))
                # repair job
                if is_od and st != "rejected" and not tl[k]:
                    local = np.flatnonzero(centre_city == ccity[k])
                    rc = int(rng.choice(local)) if len(local) and rng.random() < 0.9 else int(rng.integers(0, len(centres)))
                    assigned = rep[k] + int(rng.integers(1, 6)) * DAY
                    received = assigned + int(rng.integers(0, 5)) * DAY
                    delivered = received + int(max(2, rng.normal(centre_speed[rc], centre_speed[rc] * 0.25))) * DAY
                    if assigned > as_of:
                        continue
                    received_s = str(received) if received <= as_of else None
                    delivered_s = str(delivered) if delivered <= as_of and st == "closed" else None
                    job_id += 1
                    jobs.append((job_id, claim_id, rc + 1, str(assigned), received_s, delivered_s))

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
    order = ["lines_of_business", "cities", "customers", "vehicle_makes", "policies",
             "repair_centres", "claims", "payments", "repair_jobs"]
    with psycopg.connect(dsn, autocommit=False) as conn:
        conn.execute((HERE / "schema.sql").read_text())
        conn.execute("SET search_path = motor")
        # Policies reference earlier policies; load them without the self-reference check, then restore it.
        conn.execute("ALTER TABLE policies DROP CONSTRAINT policies_renewed_from_policy_id_fkey")
        for t in order:
            rows = tables[t]
            with conn.cursor().copy(f"COPY {t} FROM STDIN") as cp:
                for r in rows:
                    cp.write_row(r)
            print(f"{t:<18} {len(rows):>9,} rows")
        conn.execute("ALTER TABLE policies ADD CONSTRAINT policies_renewed_from_policy_id_fkey "
                     "FOREIGN KEY (renewed_from_policy_id) REFERENCES policies")
        conn.execute("INSERT INTO data_info VALUES (%s, now(), %s, %s)", (str(as_of), scale, seed))
        for sql in ("CREATE INDEX ON claims (reported_date)", "CREATE INDEX ON claims (policy_id)",
                    "CREATE INDEX ON claims (city_id)", "CREATE INDEX ON payments (claim_id)",
                    "CREATE INDEX ON repair_jobs (claim_id)", "CREATE INDEX ON repair_jobs (repair_centre_id)",
                    "CREATE INDEX ON policies (end_date)", "CREATE INDEX ON policies (renewed_from_policy_id)"):
            conn.execute(sql)
        conn.commit()
        conn.autocommit = True
        conn.execute("ANALYZE")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dsn", required=True, help="Postgres connection string for an owner/superuser account")
    ap.add_argument("--scale", type=float, default=0.1, help="share of the prototype's real-size volumes (default 0.1)")
    ap.add_argument("--as-of", default="2026-12-13", help="last date of data (default 2026-12-13)")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    as_of = np.datetime64(a.as_of)
    tables = build(a.scale, as_of, a.seed)
    load(a.dsn, tables, as_of, a.scale, a.seed)


if __name__ == "__main__":
    main()
