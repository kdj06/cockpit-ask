# Dummy database

Synthetic motor-insurance data for the cockpit "Ask your data" proof of concept. It holds no real or personal data: customers are numbers with a type, age band and city.

## Build it

```bash
pip install -r requirements.txt
export PGHOST=... PGUSER=... PGPASSWORD=...          # an admin account on Postgres 16
export COCKPIT_READER_PASSWORD='<at least 16 characters>'
./setup.sh                                          # about 15 seconds at the default scale
```

`setup.sh` creates the `cockpit` database, generates the data into the `motor` schema, and creates the read-only role `cockpit_reader` for the query API. Re-running it rebuilds everything with identical numbers (fixed seed 42).

Options: `COCKPIT_DB` (database name), `COCKPIT_SCALE` (default `0.1`; `1` gives real-size volumes, about ten times the rows).

## What's in it

Data runs from 1 December 2024 to 13 December 2026 (`data_info.data_as_of`). Monthly claim volumes follow the Tawuniya cockpit prototype, times the scale.

| Table | Rows at scale 0.1 |
| --- | ---: |
| lines_of_business | 3 |
| cities | 20 |
| customers | 110,000 |
| vehicle_makes | 24 |
| policies | 376,919 |
| repair_centres | 37 |
| claims | 94,080 |
| payments | 104,848 |
| repair_jobs | 18,050 |
| data_info | 1 |

Every table and column has a plain-English comment (`COMMENT ON`), which the query API passes to the agent as the schema description.

Patterns built in so the sample questions have clear answers: April 2026 is the total-loss peak, driven by Toyota and Hyundai; four repair centres take about 50 days from assignment to delivery against about 30 for the rest; Jeddah, Makkah and Jazan reject more claims; Shamel CP renews less often than CO.

## Read-only role

`cockpit_reader` can only SELECT from the `motor` schema. Its sessions are read-only by default, time out after 10 seconds, and cannot create tables, temporary tables included. Writes fail even if a session switches read-only off, because the role has no write permissions. The password comes from the environment and is never stored in the repository.

## Reference answers

`reference_queries.sql` answers the 10 sample questions from the task brief. The acceptance test compares the agent's numbers with these. "Last month" means the last full month before `data_as_of` (November 2026).
