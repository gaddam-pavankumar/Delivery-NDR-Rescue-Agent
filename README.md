## Live competition demo

- **Live application:** https://delivery-ndr-rescue-agent-tan.vercel.app/
- **Backend API:** https://delivery-ndr-backend.onrender.com
- **API documentation:** https://delivery-ndr-backend.onrender.com/docs
- **GitHub repository:** https://github.com/gaddam-pavankumar/Delivery-NDR-Rescue-Agent

### Technology stack

- Backend: Python, FastAPI
- Frontend: React, TypeScript, Vite
- Database: SQLite
- Integration: Dellivery TMS REST API
- Deployment: Docker, Render and Vercel
- Testing: Pytest and frontend automated tests

### Verification results

| Component | Result |
|---|---|
| Backend automated tests | 59 passed |
| Frontend automated tests | 3 passed |
| Frontend production build | Passed |
| Multilingual pilot harness | 300/300 simulated gold matches |
| Evaluator conversation isolation | Automated tests passed |
| Public evaluator message endpoint | Verified |
| Vercel-to-Render API routing | Verified |

The multilingual harness uses simulated TMS actions and development-informed examples. Its results do not represent independent hidden-test or production accuracy.

### Evaluator API

Evaluation hooks are enabled on the competition demo.

- `POST /api/eval/conversations`
- `POST /api/eval/conversations/{conversation_id}/messages`

The start endpoint requires an AWB and a valid TMS API key. The message endpoint accepts registered evaluator conversation IDs and rejects normal customer conversation IDs.

### Deployment limitations

This is a competition pilot hosted on free infrastructure. Backend cold starts, ephemeral SQLite storage and service interruptions are possible. Continuous availability through January 31, 2027, is not guaranteed.

Evaluator conversations are logically separated from normal conversations, but the deployment is not fully infrastructure-isolated. Complete live evaluator workflows, external customer outreach, production security and delivery rescue outcomes require further validation.
# Dellivery NDR rescue pilot

An NDR is a failed delivery attempt. This pilot reads Dellivery's sandbox feed, starts a WhatsApp-style browser conversation, asks the customer to confirm a proposed change, and tracks the TMS operation and shipment timeline. The desk can search cases, view the conversation, take over and send manual messages. The official brief accepts a web chat; the pilot still needs a secure way to give customers their access links and measure whether they were reached.

## Status

This is a pilot, not a verified production deployment. The deterministic multilingual parser is not an LLM. Address, slot, refusal, prepaid and opt-out operations are implemented with durable intent and read-back; real write outcomes and TMS failure scenarios are not yet verified. Reconciliation reads state and never blindly resends an uncertain write. Re-attempts scheduled are not successful deliveries, so the dashboard reports rescue percentage and savings as unavailable until delivery outcomes are verified.

The evaluator hooks are available only with `ENABLE_EVAL_HOOKS=true`. Evaluator hooks are enabled for the competition demo with
conversation-level isolation. They do not require the operator token. Full infrastructure isolation remains recommended.. `TMS_API_KEY` is read from the process environment or the root `.env`. Never commit `.env`, the original pilot pack, customer data or credentials. A status refresh is read-only; the dashboard displays observation coverage and a delivery-after-intervention proxy, which does not establish causation. Savings remain unavailable.

## Local setup on Windows

```powershell
cd C:\Users\POVAN\Desktop\nexvia\Delivery_ai_agent
# Run the next command only when .venv does not already exist:
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:OPERATOR_TOKEN = 'replace-with-a-long-random-local-token'
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Only if no `.env` exists, create one from `.env.example`; retain your existing tenant key. In a second terminal:

```powershell
cd C:\Users\POVAN\Desktop\nexvia\Delivery_ai_agent\frontend
npm ci
npm run dev
```

Open [the local UI](http://127.0.0.1:5173/) and [API documentation](http://127.0.0.1:8000/docs). The operator token must be supplied to the API process environment; the frontend keeps it in memory. Issue a customer token from a case and share it through a secure channel. Tokens expire and rotate. The sandbox credential must never be used as the operator token.

For a safe dummy-TMS demo, `docker compose -p ndr-local-check -f compose.local-check.yml up -d --build --wait` uses a separate local container database and an unreachable local TMS address. The public HTTPS overlay is described in `docs/deployment.md`; it has not been deployed.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\security_scan.py
.\.venv\Scripts\python.exe evaluation\run_harness.py
cd frontend
npm test
npm run build
```

The harness reads the private pilot pack locally, writes only to a temporary database, and uses simulated TMS actions; it prints aggregates only. Its gold data may request Sunday, which the brief prohibits. Results are date-dependent and are not live TMS evidence. See `docs/evaluation-checklist.md` for results and the HTTP 500 incident, `docs/live-tms-verification.md` for the approval-gated mutation plan, and `docs/submission.md` for the submission checklist.

## Architecture and operations

See `docs/architecture.md` for the diagram, `docs/discovery.md` for the client scope and metrics, `docs/deployment.md` for secrets and deployment boundaries, and `docs/walkthrough.md` for a short demo script. SQLite stores conversation state and TMS rate-limit records.
The current free Render deployment uses ephemeral storage.. Run one API instance until concurrency, rate limits, polling, access control, backup/restore, and the outbound channel are fully validated. Enable background polling, reconciliation and reminders explicitly through environment flags.
