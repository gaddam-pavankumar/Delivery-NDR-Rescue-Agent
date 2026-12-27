# Architecture

```mermaid
flowchart LR
  TMS[TMS sandbox] -->|paginated polling| P[Poller]
  P --> DB[(SQLite persistent store)]
  DB --> A[Deterministic conversation engine]
  A <--> C[Customer web chat]
  A -->|confirmed intent| O[Durable operation]
  O -->|idempotency key| TMS
  TMS -->|read-back| R[Read-only reconciliation]
  R --> DB
  DB --> D[Operator dashboard and timeline]
  D -->|takeover / manual message| DB
```

One FastAPI process serves API routes, optional poll/reconciliation/reminder threads, and the SQLite store. The React/Vite application is served separately; the frontend reverse proxy forwards `/api` to FastAPI. `shipments` links an external AWB to tenant hash; `conversations`, `messages`, `customer_access`, `customer_visits`, `chat_notifications`, `operations`, `timeline`, `shipment_observations`, `tms_timeline_events`, and `tms_request_log` hold persistent workflow state. Access tokens and TMS keys are not stored in plaintext in these tables. The rate-limit table stores a tenant hash and request timestamps.

A proposed action is confirmed by the customer, stored before a write, sent with a stable idempotency key, and resolved only after a matching read-back. If the response is lost, the operation stays pending unless read-back matches. Reconciliation never replays an uncertain write. A pending operation without a persisted attempt marker remains pending for operator review, including legacy records; it is not automatically dispatched or marked successful. SQLite serialization is used for the rate window; workers on different databases or hosts do not share the limit. The operator may refresh a shipment's status and timeline using a read-only TMS request; imported events are deduplicated. Dashboard observation coverage is explicit. The delivered-after-intervention proxy counts statuses observed as `DELIVERED` after a verified action, does not establish causality or the delivery event's timing, and is unavailable as a rate until all cases have observations. No savings estimate is fabricated.

The state machine includes `awaiting_response`, `collecting_information`, `awaiting_confirmation`, `writeback_pending`, `resolved`, `human_takeover`, `opted_out`, and `closed`. Local STOP persists opt-out and attempts the documented TMS opt-out; an external request already in flight cannot be recalled. An operator bearer token is scoped to the single configured tenant; customer tokens are scoped to one conversation and expire. The web chat is an accepted channel and records notifications as available or fetched; fetching is not proof of human contact. There is no built-in outbound access-delivery mechanism.

The deterministic parser has measured limitations, including the 300-example harness results in the checklist. No third-party LLM is configured. `safety.py` has a tested allowlist projection which removes all free text and PII, but it is not wired into an AI provider and is not a general-purpose PII detector. Before enabling any external AI provider, design and validate PII removal, logging protections and structured-output guardrails.
