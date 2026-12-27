# Submission checklist

The provided deadline was 26 December 2026 at 11:59 PM IST. The environment clock on the latest verification was 27 December 2026 IST; confirm with the organizers whether late submission or an extension is available. No submission receipt has been verified.

## Evidence available

- `docs/discovery.md`: brief-based scope, stakeholders, risks and measures. Verify the rendered discovery note fits the official two-page limit.
- `docs/architecture.md` and `docs/walkthrough.md`: architecture and video/interview script.
- `docs/evaluation-checklist.md`: criterion status, aggregate multilingual pilot result and the live HTTP 500 incident.
- The user-approved synthetic NDR creation returned HTTP 500. Both open and closed feeds were checked read-only; no matching synthetic name was found. No address write was attempted and the creation outcome is still uncertain.
- The 300-conversation harness uses a simulated TMS; its aggregate result is not a live or hidden-test score.

## Before public submission

1. Create the competition repository publicly only if it satisfies the official timing rules. Review every staged file; exclude `.env`, keys, local databases, backups, the pilot pack, customer data and private client documents. Do not force-add ignored material.
2. Resolve the access-delivery and 30-minute-contact gap, verify remaining multilingual behaviors and delivery outcome coverage, and review tenant isolation, token handling and operational monitoring.
3. Obtain explicit approval for any new sandbox mutation. The prior uncertain creation must never be retried; consult `docs/live-tms-verification.md` and document a new unique test strategy before requesting approval.
4. Obtain deployment authority and configure DNS, HTTPS, production secrets, persistent storage, backups, monitoring, and an isolated evaluation route. `docker-compose.public.yml` is prepared but has not been deployed or verified against real DNS or certificates.
5. Run the backend and frontend suites, production build and isolated Docker checks against the final revision. Record actual results and demonstrate only verified capabilities. Keep the sandbox incident, unavailable metrics, date-dependent harness conflict and remaining limitations visible.
6. Record and submit the requested walkthrough and repository/deployment information through the official competition process. No public repository, deployment URL or submission receipt is claimed here.
