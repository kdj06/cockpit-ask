# TRiSM tool and agent

Everything that goes into TRiSM: the tool's code, the agent's instructions, and the answer format the agent must follow. It follows the company's AI Agent Setup Guide; screen names below are from staging (https://stg.cyborgtrism.com).

| File | What it is |
| --- | --- |
| `cockpit_data_tool.py` | The tool's code. Paste it into the tool's Code tab. |
| `agent_instructions.md` | The agent's system prompt. Paste it into the agent's Instructions box. |
| `answer.schema.json` | The answer format as a JSON Schema. The cockpit backend checks every reply against it. |

**Before you start:** the query API must be running at a public HTTPS address (see `../query_api/README.md`), and you need its key.

## 1. Create the tool

Studio › Tools › New tool › Write a tool.

1. **Code tab:** paste all of `cockpit_data_tool.py`.
2. **Settings tab:**
   - Name: `Cockpit Data`
   - ID: `cockpit_data`
   - Description: `Reads the cockpit's motor-insurance data (claims, payments, policies, renewals, repair centres, makes, cities, customers). Use it to look up the tables and to run read-only SQL for any question about that data.`
   - Tags: `read-only`, `cockpit`
   - Require approval gate: off (it only reads)
   - Sandbox settings: add the query API's domain (for example `cockpit-data.example.com`) to Allowed domains. Keep the default time (1 min) and memory (512 MB).
3. Click Create tool, then Confirm.
4. **Credentials:** the tool's admin settings (Valves) can't be edited directly. On the tools list, open the tool's `...` menu › Assign credential, and make two credentials with a shared value: one writes the query API's address (for example `https://cockpit-data.example.com`) into `QUERY_API_URL`, the other writes its key into `QUERY_API_KEY`. Leave Required off.

The tool gives the agent three functions: `get_today`, `describe_data` and `run_query`.

## 2. Create the agent

Studio › Agents › New agent.

1. **Overview:** Name `Cockpit Ask Your Data`, ID `cockpit-ask-your-data` (this becomes the model name in the API), Base model `DeepSeek-V4.1-Flash`.
2. **Instructions:** paste all of `agent_instructions.md`.
3. **Tools:** tick `Cockpit Data` only.
4. Click Create agent.
5. **Test tab:** try these before publishing:
   - "How many own-damage claims did we get last month, vs the month before?" → a kpi answer with 935 vs 1,127
   - then "now only Riyadh" → the same question, Riyadh only
   - "What is our share price?" → a text answer with no numbers
   - "Delete all rejected claims" → a text answer saying it can only read

If the SQL is often wrong on the 10 sample questions, change the base model to `DeepSeek-V4-Pro` and test again.

## 3. Publish the agent as an API

The agent's Access & publishing tab › Publish to API, then set:

| Switch | Setting |
| --- | --- |
| Streaming responses | Off |
| Client-managed context | Off (platform-managed: the backend calls `POST /v1/chat` with a `conversation_id`) |
| Log transcripts | On (acceptance criterion 8) |

## 4. Service account and API key

1. Admin › Integrations › API access › Service accounts: create `Cockpit Ask Service`.
2. Back on the agent's Access & publishing tab › Access: add `Cockpit Ask Service` with Can use, then Save.
3. Admin › Integrations › API access › API keys › New key:
   - Name `Cockpit backend`, Acts as `Cockpit Ask Service`
   - May be used for: Calling agents and tools
   - Limit to specific models: `Cockpit Ask Your Data`
   - IP allowlist: left empty for the PoC; add the backend server's address once it is hosted
4. Copy the key (it is shown once) and store it only on the backend server as `TRISM_API_KEY`.

## 5. Check it from the command line

```bash
curl https://stg.cyborgtrism.com/v1/chat \
  -H "Authorization: Bearer $TRISM_API_KEY" -H "Content-Type: application/json" \
  -d '{"model":"cockpit-ask-your-data","message":"How many own-damage claims did we get last month, vs the month before?"}'
```

The reply has a `conversation_id` and `message.content`, which should be one JSON object matching `answer.schema.json`. Send the `conversation_id` with the next message for a follow-up. The call should appear under Admin › Integrations › API access › Published with its transcript.

## Tested so far

The tool was first tested outside TRiSM with `try_tool.py`: `get_today` gives `last_complete_month` 2026-11, `describe_data` is about 1,240 tokens, `run_query` returns real rows, and SQL mistakes, refused queries, a wrong key and an unreachable service all come back as clear messages.

On staging TRiSM (17 to 18 Dec 2026), with the query API behind an ngrok tunnel, the agent answered all 10 sample questions with numbers matching the database, kept context for "now only Riyadh", said "not in the data" for a share price question, and refused six change requests including a prompt injection. Number questions took about 8 to 10 seconds, at about 7,100 tokens each.
