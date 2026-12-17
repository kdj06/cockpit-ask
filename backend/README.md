# Cockpit backend

Serves the cockpit page and is the only part that talks to TRiSM. The browser never sees the TRiSM API key.

```
browser ── /api/ask ──> backend ── POST /v1/chat ──> TRiSM agent ── tool ──> query API ──> PostgreSQL
```

What it does:

- Signs users in (test users in `users.json`, passwords stored as salted hashes).
- Sends each question to the `cockpit-ask-your-data` agent, with the signed-in user as `end_user_id`.
- Checks every reply against `trism/answer.schema.json`. A reply that fails becomes a plain text answer (`fallback: true`).
- Keeps pinned cards and saved reports per user in `data/cockpit.sqlite3`.

## Run it on Windows (PowerShell, from this folder)

```powershell
pip install -r requirements.txt
python users.py add khadejah
$env:TRISM_API_KEY_FILE = "C:\Users\khade\Downloads\trism-cockpit-key.txt"
$env:SESSION_SECRET = python -c "import secrets; print(secrets.token_urlsafe(48))"
python -m uvicorn app:app_from_env --factory --port 8000
```

Then open http://127.0.0.1:8000 and sign in. The page itself is built by `cockpit/build_page.py` (see `cockpit/README.md`).

## Tests

```powershell
python -m pytest -q
```

The tests use a stand-in for TRiSM, so they need no key and no network.

## Endpoints

| Method and path | Purpose |
|---|---|
| `POST /api/login`, `POST /api/logout`, `GET /api/me` | Sign in and out |
| `POST /api/ask` | `{question, conversation_id?}` → `{conversation_id, answer, fallback, elapsed_ms}` |
| `DELETE /api/conversations/{id}` | New conversation: deletes the old one in TRiSM |
| `POST /api/refresh` | Re-asks a pinned card's standalone question in a throwaway conversation |
| `GET`/`PUT /api/draft` | The current set of pinned cards, in order |
| `GET`/`POST /api/reports`, `GET`/`PUT`/`DELETE /api/reports/{id}` | Saved reports |

Errors: `401` not signed in, `504` TRiSM took longer than 45 s, `502` TRiSM refused or failed.
