# Discovery

## Evidence and scope

The pilot pack contains 2,000 seeded NDRs and 300 sample dialogues: 101 unreachable, 70 address, 47 future-delivery, 45 refusal, and 37 COD-not-ready examples. Languages are English (94), Hindi (69), Hinglish (88), and Tamil (49). The client’s stated aim is chat contact within 30 minutes, correct the recoverable cases, and give the 40-person desk takeover visibility. Four-week targets are RTO below 24% (from 31%), re-attempt success above 70%, and median resolution under two hours.

Customers need a clear conversation in their language; the desk needs context and takeover; couriers need accurate TMS updates; brands need lower returns without unauthorized promises; TMS engineering needs safe traffic. Today the desk works from spreadsheets and manually calls customers, reaching roughly 35%, often too late. The pilot proposes a customer web chat, deterministic intent collection with confirmation, controlled TMS writes and an operator timeline.

In scope: tenant-isolated event ingest, the five supplied reason codes, one reminder then ops escalation, STOP, address/slot validation, durable outcomes, and the two requested evaluation route shapes. Out of scope: making payment links, refunds, discounts, delivery guarantees, or importing the pilot PII into a public repository.

## Constraints and trade-offs

The TMS is paginated (50), rate-limited to 30/key/minute, has a fallible webhook and intermittent 500s. It supports `Idempotency-Key`; lost write responses must reconcile rather than retry blindly. The brief requires dates today–three days ahead, no Sunday, and morning/afternoon/evening slots. Address correction needs house/flat, landmark and pincode; serviceability must be checked by the published endpoint before production write-back.

The sandbox root documentation is reachable and confirms the NDR feed and shipment action endpoints. An earlier read-only check found the expected address and timeline on an existing shipment. Current write behavior and uncertain-write reconciliation have not been verified against live sandbox mutations.

Assumptions: the web chat meets the brief's permitted channel, customers can receive their access securely, and the selected sandbox's response fields match the documented examples. Risks: no confirmed access-delivery channel, limited language extraction, lost TMS write responses, Sunday/date interpretation, database contention, a compromised shared operator token, and unverified delivery-success data. Use one process and one tenant for the pilot, retain uncertain operations for review, and do not claim customer contact from a stored opening message.

## Week-one measures

Track contact-within-30-minutes, reply rate, one-reminder rate, opt-outs, human takeovers, confirmed re-attempts, completed (not merely scheduled) deliveries, RTO confirmations, TMS reconciliation failures, resolution duration, and cost per rescued shipment. Review daily by tenant/brand/language and audit all write-back-pending records.
