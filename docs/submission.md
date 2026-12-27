# Competition Submission

## Project: Dellivery NDR Rescue Agent

An automated multilingual delivery recovery agent that handles failed delivery attempts, collects customer preferences, confirms proposed actions, integrates with the TMS and provides an operations dashboard.

## Submission links

- Live application: https://delivery-ndr-rescue-agent-tan.vercel.app/
- Backend: https://delivery-ndr-backend.onrender.com
- API documentation: https://delivery-ndr-backend.onrender.com/docs
- Source code: https://github.com/gaddam-pavankumar/Delivery-NDR-Rescue-Agent

## Implemented capabilities

- NDR ingestion and conversation orchestration
- English, Hindi, Hinglish and Tamil conversation handling
- Delivery rescheduling and address correction
- Pincode validation and customer confirmation
- Refusal, prepaid conversion and opt-out handling
- TMS write-back and read-only reconciliation
- Operations dashboard and human takeover
- Shipment timeline and operational metrics
- Customer access tokens and evaluator conversation isolation

## Verification results

- Backend: 59 automated tests passed.
- Frontend: 3 automated tests passed.
- Frontend production build: passed.
- Pilot evaluation: 300/300 simulated gold matches on development-informed examples.
- Public evaluator message endpoint: verified.
- Vercel-to-Render API routing: verified.

The simulated evaluation does not establish hidden-test accuracy or real-world delivery recovery performance.

## Deployment

The frontend is deployed on Vercel and the Dockerized FastAPI backend on Render. Evaluator hooks are enabled. Conversation-level evaluator isolation is implemented and tested.

## Supporting documentation

- `docs/discovery.md`
- `docs/architecture.md`
- `docs/deployment.md`
- `docs/evaluation-checklist.md`
- `docs/live-tms-verification.md`
- `docs/walkthrough.md`

## Known limitations

- Free hosting may experience cold starts and interruptions.
- SQLite storage on Render is ephemeral.
- The conversation engine uses deterministic multilingual logic rather than an external LLM.
- Complete live evaluator workflows and all TMS write-back scenarios remain unverified.
- A previous approved synthetic NDR creation returned HTTP 500 with an uncertain outcome. It was not retried.
- Secure external customer outreach and the 30-minute contact target remain unverified.
- Full infrastructure isolation and production-grade abuse protection require further work.
- Actual RTO reduction and financial savings have not been established.
- Continuous availability through January 31, 2027, cannot be guaranteed.

## Final submission checklist

- [x] Public GitHub repository
- [x] Frontend deployment
- [x] Backend deployment
- [x] Automated tests
- [x] Evaluator hooks enabled
- [x] Public API routing verified
- [ ] Verify discovery document length
- [ ] Record demonstration video
- [ ] Submit competition form
- [ ] Confirm submission receipt