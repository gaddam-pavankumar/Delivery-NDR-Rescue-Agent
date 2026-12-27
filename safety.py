"""Defensive projection for future third-party AI integrations.

No LLM provider is currently configured. This allowlist intentionally excludes
free text and customer details; it is not a general-purpose PII detector.
"""
REASONS={"CUSTOMER_NOT_REACHABLE","ADDRESS_ISSUE","CUSTOMER_REFUSED","COD_NOT_READY","FUTURE_DELIVERY_REQUESTED"}
LANGUAGES={"en","hi","hinglish","ta"}

def safe_external_context(shipment):
    reason=shipment.get("reason_code")
    customer=shipment.get("customer")
    language=customer.get("preferred_language") if isinstance(customer,dict) else None
    return {"reason_code":reason if isinstance(reason,str) and reason in REASONS else "UNKNOWN", "language":language if isinstance(language,str) and language in LANGUAGES else "unknown", "customer_text":"[REDACTED]"}
