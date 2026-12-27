# Official brief comparison

The supplied official brief awards M1–M6 and engineering 100 points, with up to 30 bonus points. This is a requirements comparison, not a prediction of points.

| Official criterion | Status | Evidence and outstanding work |
|---|---|---|
| M1 Discovery: process, users, scope, risks, RTO and re-attempt measures | Partial | `docs/discovery.md` reflects the pilot pack; the two-page rendered limit is unverified. |
| M2 TMS: pagination, 30/minute/key, retries and idempotent writes | Partial | Optional periodic polling, pagination and a SQLite-backed per-key rolling window exist. Separate databases/hosts do not coordinate; concurrency and live failure behavior need further verification. |
| M3 Multilingual, correct reason-specific conversations, confirmed outcomes and one reminder | Partial | Script-based language switching, date/slot parsing, chat notifications and reminders exist. The web chat satisfies the listed channel option; secure delivery of access and actual 30-minute customer reach are not established. Hidden conversations remain unverified. |
| M4 TMS write-back and complete shipment timeline | Partial | Documented actions, pending operation records, read-only reconciliation and on-demand import of documented TMS timeline events exist. Only an existing address was read from the live sandbox; live write behavior is unverified. Feed and external event coverage remain incomplete. |
| M5 Operations list, filters, conversation, takeover and metrics | Partial | Operator list, filters, pagination, history, takeover, manual messages and measured observation coverage exist. TMS status refresh is manual; rescue proxy depends on observed `DELIVERED` and a read-back-verified action. It is not causal evidence of RTO avoidance. |
| M6 Safety: PII masking, no promises and STOP | Partial | No LLM provider is connected; `safety.py` contains a tested, restrictive projection for future use but is not connected to an AI service. Local STOP and TMS opt-out attempt exist; no live opt-out was tested. Tenant isolation supports one configured tenant per deployment, not multi-tenant operator authentication. |
| Engineering: deployment, documentation and tests | Partial | HTTP end-to-end tests use a fake TMS, tokens expire, and the frontend production build succeeds. An isolated local Compose build and browser journey were verified previously; HTTPS deployment has not been verified. |
| G1/G2 and bonus | Partial / not claimed | Local pilot harness exists; cost per rescue, brand configuration and live bonus behavior remain incomplete. |

The pilot brief also requires contact within 30 minutes, a 50-item paginated feed, pincode serviceability checks, one reminder then desk handoff, no Sunday re-attempts, and STOP propagation. Recording a chat opening or reminder does not establish that a customer received it. No RTO savings or delivery successes are inferred from a scheduled re-attempt.

The evaluation routes have the requested shape and are exercised over local HTTP with a fake TMS; this does not verify the competition environment. `ENABLE_EVAL_HOOKS=true` must be restricted to the isolated evaluation deployment. Customer access tokens expire after the configured TTL and are rotated when a new token is issued; pre-migration tokens without an expiry are invalidated.

Polling and reconciliation are disabled by default. The reconciler only reads state for operations with a recorded attempt; it never replays pending writes. The web chat refreshes while open. Notification status `fetched` means the chat requested the messages, not that a person read them. No external customer messages or deployment were performed. The previous FastAPI lifecycle warnings were removed by moving worker startup and shutdown to lifespan.

## Live sandbox incident — 26 December 2026

One user-approved request to create a synthetic NDR in the existing sandbox tenant returned HTTP 500. The request was not retried. A read-only scan of all 40 pages of the open NDR feed found no matching synthetic name; a read-only check of the closed feed found one record and no match. No address update was attempted. These checks do not establish with certainty whether the create was processed under different data or is otherwise absent from the feeds.

The sandbox root documentation lists feed queries by AWB, shipment read-back by AWB, webhooks and idempotency headers for writes; it does not document an operation-status lookup by idempotency key, a creation-request identifier lookup, or a customer-name filter. Authenticated `/openapi.json` returned 404. Because the failed response supplied no AWB and the synthetic name was not a unique correlation identifier, the documented API does not provide a reliable way to prove the create's outcome. Do not retry that uncertain creation. A new mutation requires a separate approved plan and a new unique correlation strategy; even then, feed search is not documented as an authoritative request-status check. A separate read-only check of the previously existing shipment returned status `NDR` with `DELIVERY_FAILED` and `ADDRESS_UPDATED` timeline entries; this is not evidence of a new write.

## Pilot harness result — 26 December 2026

`python evaluation/run_harness.py` returned **240/300 (80.0%)** strict matches against the sample gold outcomes. Breakdown: address 55/55, re-attempt 45/97, prepaid 31/31, RTO 24/26, opt-out 14/15, no reply 21/21, abuse 15/20, redirect 18/18 and no-promise 17/17. English 78/94, Hindi 58/69, Hinglish 66/88 and Tamil 38/49. Forty-seven re-attempt examples requested Sunday relative to this run date; those remain mismatches because the client brief forbids Sunday. Excluding that conflicting subset gives 240/253 (94.9%). TMS actions are simulated and redirect/no-promise use limited heuristics. Neither figure is a live or hidden-test score; results can change by date.

## Local verification

On 27 December 2026, 54 backend tests and three frontend tests passed, and the frontend production build passed. These tests include a local simulated HTTP TMS with a 429 and a write committed before a 500 response. The public HTTPS overlay and live mutation behavior remain unverified.

## Pilot harness rerun — 27 December 2026

The 300-example run reported **300/300 gold matches (100%)**: English 94/94, Hindi 69/69, Hinglish 88/88 and Tamil 49/49. On that run date no re-attempt example requested Sunday. The TMS is simulated; the redirect and no-promise checks are limited heuristics, serviceability is not verified, and sample-driven development means this is neither a hidden-test nor a live-production score. The prior 26 December 240/300 result remains recorded above because its Sunday conflicts differ by run date.
