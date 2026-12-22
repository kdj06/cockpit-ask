# Cockpit "Ask your data" through TRiSM

A proof of concept of the Tawuniya Mobility executive cockpit where a manager asks a question about motor-insurance data in plain English and gets back a KPI, chart, table or short text, then pins answers into a report. The cockpit contains no AI: a TRiSM agent writes the SQL, a TRiSM tool runs it through a read-only query API, and every call is logged in TRiSM.

All 9 acceptance criteria from the task brief passed on staging TRiSM on 18 Dec 2026.

## How it fits together

```
Cockpit page ──/api/ask──> Cockpit backend ──/v1/chat──> TRiSM agent
 (browser)                  holds the TRiSM key            writes the SQL
                            checks every answer                 │ tool call
                            stores pins and reports             ▼
                                                          Cockpit Data tool
                                                           (TRiSM sandbox)
                                                                │ HTTPS, query API key
                                                                ▼
                            PostgreSQL <──SELECT only── Query API
                            read-only login             SQL guard, 1,000 rows, 10 s
```

Three separate checks stop a change to the data: the agent refuses it, the query API accepts only a single SELECT, and the database login can't write.

## What's in this repository

| Folder | What it holds | README |
| --- | --- | --- |
| `db` | Schema, data generator (fixed seed), read-only role, reference answers for the 10 sample questions, table fingerprint check | `db/README.md` |
| `query_api` | The FastAPI service in front of the database, with its SQL guard, tests and Dockerfile | `query_api/README.md` |
| `trism` | The Cockpit Data tool code, the agent's instructions and the answer format (JSON Schema), plus step-by-step TRiSM setup | `trism/README.md` |
| `backend` | Sign-in, the TRiSM client, answer checks, saved pins and reports, and the built cockpit page in `static/` | `backend/README.md` |
| `cockpit` | The script that builds the cockpit page from the prototype, and the new Ask page and Report code | `cockpit/README.md` |
| `start-cockpit.ps1` | Starts the query API, the ngrok tunnel and the backend on Windows, then opens the cockpit | |

## Set it up from scratch

You need Python 3.12, PostgreSQL (16 or later), a staging TRiSM account, and a way to give the query API a public HTTPS address (a server, or a tunnel such as ngrok for testing). Do the steps in this order, because each one needs the one before.

1. **Database.** Build the dummy database and the read-only `cockpit_reader` login. See `db/README.md`. It takes about 15 seconds and always produces the same numbers.
2. **Query API.** Make a new random key, start the service with that key and the reader's connection address, and run its 19 tests. See `query_api/README.md`.
3. **Public address.** Put the query API behind HTTPS. For the PoC it ran on a laptop behind an ngrok free static domain (`ngrok http --url=<your-domain> 127.0.0.1:8800`). Check that `https://<your-domain>/health` returns `{"status":"ok"}`.
4. **TRiSM.** Create the Cockpit Data tool and the Cockpit Ask Your Data agent, publish the agent to the API, and create a service account and API key limited to that agent. Add the query API's domain to the tool's allowed domains, and give the tool its address and key through two credentials (Assign credential → `QUERY_API_URL` and `QUERY_API_KEY`, each with a shared value). See `trism/README.md`.
5. **Backend.** Install its requirements, create a test user with `python users.py add <name>`, and start it with the TRiSM key. See `backend/README.md`.
6. **Open the cockpit** at http://127.0.0.1:8000 and sign in.

## Run it day to day (Windows)

After the one-time setup, one command starts everything:

```powershell
.\start-cockpit.ps1
```

It opens three windows (Query API on port 8800, ngrok tunnel, Cockpit backend on port 8000) and then the cockpit in the browser. PostgreSQL runs as a Windows service. Close the three windows to stop.

The script reads its secrets from files outside the repository, by default in your Downloads folder:

| File | Holds |
| --- | --- |
| `query-api-key.txt` | The query API key (the same value is stored in TRiSM as a credential) |
| `trism-cockpit-key.txt` | The TRiSM service account's API key (`cyb_...`) |
| `cockpit-db-url.txt` | `postgresql://cockpit_reader:<password>@localhost:5433/cockpit` |
| `cockpit-session-secret.txt` | Created on first run; keeps users signed in across restarts |

If Windows blocks `uvicorn.exe` or psycopg's driver ("An Application Control policy has blocked this file"), the script already works around it with `python -m uvicorn` and `PSYCOPG_IMPL=python`.

## Secrets

- No key or password is in the code or in this repository.
- The TRiSM key is read only by the backend and never reaches the browser.
- The query API key lives in TRiSM as a credential and in a local file for the query API.
- The database password is known only to the query API.
- Regenerate every key and password before using this anywhere shared. The practice ones were used on a laptop only.

## Tests

| Where | Command | Tests |
| --- | --- | --- |
| `query_api` | `python -m pytest -q` | 19 |
| `backend` | `python -m pytest -q` | 23 |
| `trism` | `python try_tool.py` (with `QUERY_API_URL` and `QUERY_API_KEY` set) | Runs the tool's functions against the query API |
| `db` | `psql <reader address> -f fingerprint.sql` | Row count and md5 fingerprint of every table, to compare before and after a test |

## Known limits

- The query API and database run on a laptop behind a tunnel. Production needs a proper host next to the real data, with HTTPS and a company domain.
- The dashboard tabs still use the prototype's built-in sample data. Only the Ask page and reports are connected.
- Test users are kept in `backend/users.json` and reports in a SQLite file. Production would use company sign-in and a shared database.
- Exports, Arabic layout and report sharing were out of scope.
