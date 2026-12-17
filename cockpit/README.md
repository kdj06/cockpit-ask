# Cockpit page

`backend/static/cockpit.html` is built from the prototype cockpit. The dashboard tabs keep their built-in sample data (out of scope for the PoC). The Ask page and the Report panel are replaced by `ask_and_reports.js`, which talks to the backend, and a sign-in screen is added.

To rebuild after changing `ask_and_reports.js`:

```powershell
python cockpit\build_page.py <path to Tawuniya_Mobility_Executive_Cockpit_1_1.html> backend\static\cockpit.html
```

What the page does:

- Ask: sends the question to `/api/ask` with the current conversation id, so follow-ups keep context. "New conversation" starts over.
- Draws each answer by its `view`: KPI with comparison, line / bar / stacked bar / horizontal bar / donut charts, tables, or text.
- "See data" shows any chart as a table; "Show SQL" shows the queries the agent ran.
- Loading shows a seconds counter; errors and timeouts show a message with "Try again". The page never waits more than 60 seconds.
- Pins are saved on the server, so they survive a reload. Reports can be saved, renamed, reordered (↑ ↓), refreshed and deleted.
- Refresh asks each pinned question again in a fresh conversation. If the new answer comes back without its numbers, the card keeps its previous data and says so.
