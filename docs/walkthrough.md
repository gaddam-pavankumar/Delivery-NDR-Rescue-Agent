# Walkthrough and client role-play

## Short video script

1. Introduce the problem: first-attempt failures create desk workload and avoidable RTO costs.
2. Show the operations list, filters, timeline and pending write state. Explain that a scheduled re-attempt is not a delivered parcel.
3. Open a synthetic customer chat, provide a corrected address, and show the explicit confirmation. In the isolated demo the TMS is unavailable, so the update remains pending rather than being reported as successful.
4. Show human takeover and STOP, then explain the persistent operation, idempotency key, rate limit and read-only reconciliation.
5. Show the local harness result and state clearly that the TMS was simulated. Close with the remaining access delivery, live verification and deployment steps.

An event enters with an AWB (the external shipment identifier). A customer receives a reason-specific opening. The agent collects a slot or complete address, repeats the proposed action, and only queues the write after an affirmative confirmation. The timeline records each turn and operation.

Role-play: a customer says a rescheduled delivery was sent to the old address. Containment: pause automation and keep the shipment in human takeover; do not send another reschedule. Impact: missed handoff and potential RTO. Root cause: address intent lacked a confirmation or TMS acknowledgement. Corrective action: compare the confirmed payload and TMS read-back, then let an operator correct it. Prevention: require all address fields, idempotency keys, write reconciliation, and an alert for pending writes.
