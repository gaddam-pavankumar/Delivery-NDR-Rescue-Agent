"""Local-only fake TMS for the HTTP end-to-end test; never deploy this module."""
import main

class FakeTMS:
    address = {}
    writes = 0
    def __init__(self, key): pass
    def pincode(self, pincode): return {"valid": True, "serviceable": True}
    def get_ndr(self, awb): return {"awb": awb, "reason_code":"ADDRESS_ISSUE", "address":{"city":"Hyderabad"}}
    def update_address(self, awb, payload, idem):
        type(self).address = dict(payload)
        type(self).writes += 1
    def get_shipment(self, awb): return {"address": self.address, "opted_out": True}
    def opt_out(self, awb, idem): pass

main.TMS = FakeTMS
app = main.app
