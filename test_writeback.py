import json
import uuid

import pytest
import main


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB", tmp_path / "test.db")
    main.init_db()
    main.TMS_KEYS.clear()
    yield
    main.TMS_KEYS.clear()


@pytest.mark.parametrize("matches", [True, False])
def test_address_requires_readback_and_persists_intent(isolated_db, monkeypatch, matches):
    payload = {"line1": "Flat 302 Green Apartments", "landmark": "Metro Station", "city": "Hyderabad", "pincode": "500032"}
    cid, _ = main.create_conversation({"awb": str(uuid.uuid4()), "reason_code": "ADDRESS_ISSUE", "address": {"city": "Hyderabad"}}, "secret")
    writes = []

    def write(self, awb, body, idem):
        with main.connection() as db:
            assert db.execute("SELECT status FROM operations WHERE idem_key=?", (idem,)).fetchone()[0] == "pending"
        writes.append(idem)
        return {"status": "ok"}

    monkeypatch.setattr(main.TMS, "update_address", write)
    monkeypatch.setattr(main.TMS, "pincode", lambda self, pin: {"valid": True, "serviceable": True})
    monkeypatch.setattr(main.TMS, "get_shipment", lambda self, awb: {"address": payload if matches else {"line1": "old"}})
    main.respond(cid, "Flat 302 Green Apartments, near Metro Station, city Hyderabad, pincode 500032")
    main.respond(cid, "yes")
    with main.connection() as db:
        status = db.execute("SELECT status FROM operations WHERE conversation_id=?", (cid,)).fetchone()[0]
        state = db.execute("SELECT state FROM conversations WHERE id=?", (cid,)).fetchone()[0]
        events = [r[0] for r in db.execute("SELECT event FROM timeline WHERE awb=(SELECT awb FROM conversations WHERE id=?) ORDER BY id",(cid,))]
    assert status == ("completed" if matches else "pending")
    assert state == ("resolved" if matches else "writeback_pending")
    assert events.index("customer_confirmed") < events.index("operation_created") < events.index("writeback_attempted")
    assert len(writes) == 1


def test_unserviceable_pincode_never_writes(isolated_db, monkeypatch):
    cid, _ = main.create_conversation({"awb": str(uuid.uuid4()), "reason_code": "ADDRESS_ISSUE", "address": {"city": "Hyderabad"}}, "secret")
    monkeypatch.setattr(main.TMS, "pincode", lambda self, pin: {"valid": True, "serviceable": False})
    def unexpected_write(*args):
        pytest.fail("unserviceable address must not be written")
    monkeypatch.setattr(main.TMS, "update_address", unexpected_write)
    main.respond(cid, "Flat 302 Green Apartments, near Metro Station, city Hyderabad, pincode 500032")
    main.respond(cid, "yes")
    with main.connection() as db:
        assert db.execute("SELECT status FROM operations WHERE conversation_id=?", (cid,)).fetchone()[0] == "pending"


def test_lost_address_response_is_reconciled_without_second_write(isolated_db, monkeypatch):
    payload = {"line1": "Flat 302 Green Apartments", "landmark": "Metro Station", "city": "Hyderabad", "pincode": "500032"}
    cid, _ = main.create_conversation({"awb": str(uuid.uuid4()), "reason_code": "ADDRESS_ISSUE", "address": {"city": "Hyderabad"}}, "secret")
    calls = []
    def lost(*args):
        calls.append(1)
        raise RuntimeError("lost response")
    monkeypatch.setattr(main.TMS, "pincode", lambda self, pin: {"valid": True, "serviceable": True})
    monkeypatch.setattr(main.TMS, "update_address", lost)
    monkeypatch.setattr(main.TMS, "get_shipment", lambda self, awb: {"address": payload})
    main.respond(cid, "Flat 302 Green Apartments, near Metro Station, city Hyderabad, pincode 500032")
    main.respond(cid, "yes")
    assert len(calls) == 1
    with main.connection() as db:
        assert db.execute("SELECT status FROM operations WHERE conversation_id=?", (cid,)).fetchone()[0] == "completed"


def test_another_tenant_cannot_replace_same_awb(isolated_db):
    from fastapi import HTTPException
    event = {"awb": "same-awb", "reason_code": "ADDRESS_ISSUE"}
    cid, _ = main.create_conversation(event, "first-key")
    with pytest.raises(HTTPException) as exc:
        main.create_conversation(event, "second-key")
    assert exc.value.status_code == 409
    with main.connection() as db:
        assert db.execute("SELECT tenant_hash FROM shipments WHERE awb=?", (event["awb"],)).fetchone()[0] == main.tenant("first-key")
        assert db.execute("SELECT id FROM conversations WHERE id=?", (cid,)).fetchone()
