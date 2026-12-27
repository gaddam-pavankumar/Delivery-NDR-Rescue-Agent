from safety import safe_external_context

def test_external_projection_excludes_all_customer_and_address_text():
    shipment={"reason_code":"ADDRESS_ISSUE","customer":{"name":"Example Person","phone":"9876543210","preferred_language":"hi"},"address":{"line1":"Flat 7 Example Road","pincode":"110016"},"customer_text":"My number is 9876543210 and I live at Flat 7"}
    result=safe_external_context(shipment)
    assert result=={"reason_code":"ADDRESS_ISSUE","language":"hi","customer_text":"[REDACTED]"}
    assert "9876543210" not in str(result) and "Flat 7" not in str(result)

def test_external_projection_rejects_untrusted_shapes():
    assert safe_external_context({"reason_code":[],"customer":None})=={"reason_code":"UNKNOWN","language":"unknown","customer_text":"[REDACTED]"}
