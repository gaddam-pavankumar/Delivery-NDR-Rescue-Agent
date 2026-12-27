import pytest
from pydantic import ValidationError
from main import NdrRequest, decide_action, sample_ndr

def test_unreachable_call_customer():
    assert decide_action("customer unreachable") == "call customer"

def test_address_issue():
    assert decide_action("address issue") == "verify address"

def test_unknown_reason():
    assert decide_action("payment pending") == "manual review"   

def test_empty_reason():
    assert decide_action("") == "manual review"

def test_ndr_root():
    response = sample_ndr(NdrRequest(shipment_id="ship-1", status="failed", reason="customer unreachable"))
    assert response["action"] == "call customer"
    assert response["shipment_id"] == "ship-1"

def test_ndr_requires_shipment_id():
    with pytest.raises(ValidationError):
        NdrRequest(status="failed", reason="customer unreachable")
