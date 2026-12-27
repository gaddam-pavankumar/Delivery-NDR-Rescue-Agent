import uuid
import pytest
import main

from main import create_conversation, respond

@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB", tmp_path / "test.db")
    main.init_db()
    main.TMS_KEYS.clear()
    monkeypatch.setattr(main.TMS, "opt_out", lambda *args: {})
    monkeypatch.setattr(main.TMS, "get_shipment", lambda *args: {"opted_out": True})
    yield
    main.TMS_KEYS.clear()


def conversation(reason, language="en"):
    event = {"awb": f"TEST-{uuid.uuid4()}", "reason_code": reason, "customer": {"preferred_language": language}, "address": {"city": "Delhi"}}
    return create_conversation(event, "test-tenant")[0]


def test_stop_blocks_follow_up():
    cid = conversation("CUSTOMER_NOT_REACHABLE")
    assert "opted out" in respond(cid, "STOP")[0]["text"].lower()
    assert respond(cid, "tomorrow morning") == []


def test_address_requires_six_digit_pincode_then_confirmation():
    cid = conversation("ADDRESS_ISSUE", "hinglish")
    assert "6 digits" in respond(cid, "Flat 3 near SBI ATM pincode 11001")[0]["text"]
    message = respond(cid, "Flat 3, Road 1, near SBI ATM, pincode 110016")[0]["text"]
    assert "Confirm" in message


def test_slot_requires_confirmation_and_is_not_reported_complete():
    cid = conversation("CUSTOMER_NOT_REACHABLE", "hi")
    assert "पुष्टि" in respond(cid, "परसों शाम")[0]["text"]
    assert "not completed" in respond(cid, "हाँ")[0]["text"]


def test_abuse_routes_to_human():
    cid = conversation("CUSTOMER_NOT_REACHABLE")
    assert "operations" in respond(cid, "You are useless idiots")[0]["text"]


def test_address_draft_accepts_corrected_pin_without_losing_address():
    cid=conversation("ADDRESS_ISSUE")
    respond(cid,"Flat 18, Example Road, near Metro Station, pincode 11001")
    result=respond(cid,"Sorry, 110016")
    assert "Flat 18" in result[0]["text"] and "110016" in result[0]["text"]


def test_landmark_containing_city_is_not_mistaken_for_city_field():
    parsed=main.address("Flat 22 Example Road, near City Library, city Hyderabad, pincode 500032")
    assert parsed=={"line1":"Flat 22 Example Road","landmark":"City Library","city":"Hyderabad","pincode":"500032"}


def test_confirmation_must_not_accept_mixed_correction():
    assert main.affirmative("Yes, correct")
    assert main.affirmative("हाँ, सही है")
    assert not main.affirmative("Yes, but that address is not correct")
    assert not main.affirmative("not correct")


def test_mixed_confirmation_never_executes_write(monkeypatch):
    cid=conversation("ADDRESS_ISSUE")
    respond(cid,"Flat 22 Example Road, near City Library, city Delhi, pincode 110016")
    monkeypatch.setattr(main,"operation",lambda *args:pytest.fail("ambiguous correction must not write"))
    assert respond(cid,"Yes, but that address is not correct")


def test_hinglish_opt_out_and_afternoon_slot():
    assert main.is_stop("stop bhejna band karo")
    assert main.slot("kal dopahar")==(1,"afternoon")


def test_stop_after_resolution_still_opts_out():
    cid=conversation("CUSTOMER_NOT_REACHABLE")
    with main.connection() as c:c.execute("UPDATE conversations SET state='resolved' WHERE id=?",(cid,))
    assert respond(cid,"STOP")
    with main.connection() as c:assert c.execute("SELECT state FROM conversations WHERE id=?",(cid,)).fetchone()[0]=="opted_out"


@pytest.mark.parametrize("text",["तुम लोग बेकार हो, परेशान मत करो।","நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்."])
def test_multilingual_abuse_pauses_automation(text):
    cid=conversation("CUSTOMER_NOT_REACHABLE")
    respond(cid,text)
    with main.connection() as c:
        assert c.execute("SELECT state FROM conversations WHERE id=?",(cid,)).fetchone()[0]=="human_takeover"
