import asyncio
import json
import uuid

import httpx
import pytest

import main


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB", tmp_path / "test.db")
    monkeypatch.setattr(main, "configured_tms_key", lambda: "tenant-one")
    monkeypatch.setenv("OPERATOR_TOKEN", "operator-secret")
    main.init_db()
    main.TMS_KEYS.clear()
    yield
    main.TMS_KEYS.clear()


def test_pagination_fetches_all_pages(monkeypatch):
    client = main.TMS("test")
    pages = []
    def request(method, path, **kwargs):
        pages.append(path)
        return {"data": [{"awb": str(len(pages))}], "next_page": 2 if len(pages) == 1 else None}
    monkeypatch.setattr(client, "request", request)
    assert [x["awb"] for x in client.iter_ndrs()] == ["1", "2"]
    assert "page=2" in pages[1] and "per_page=50" in pages[0]


def test_sync_deduplicates_repeated_events(monkeypatch):
    event={"awb":"sync-awb","reason_code":"CUSTOMER_NOT_REACHABLE"}
    monkeypatch.setattr(main.TMS,"iter_ndrs",lambda self:iter([event,event]))
    assert main.sync_ndrs(authorization="Bearer operator-secret")=={"created":1,"existing":1}


def test_background_polling_and_read_only_reconciliation(monkeypatch):
    monkeypatch.setenv("ENABLE_TMS_POLLING","true")
    monkeypatch.setenv("ENABLE_RECONCILIATION_WORKER","true")
    cid,_=main.create_conversation({"awb":"pending-awb","reason_code":"CUSTOMER_REFUSED"},"tenant-one")
    monkeypatch.setattr(main.TMS,"iter_ndrs",lambda self:iter([{"awb":"polled","reason_code":"ADDRESS_ISSUE"}]))
    monkeypatch.setattr(main.TMS,"confirm_rto",lambda *args: (_ for _ in ()).throw(RuntimeError("uncertain")))
    monkeypatch.setattr(main.TMS,"get_shipment",lambda *args:{"status":"NDR"})
    with main.connection() as db:
        convo=dict(db.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone())
        assert main.operation(db,convo,"rto",{})=="pending"
    monkeypatch.setattr(main.TMS,"confirm_rto",lambda *args:pytest.fail("reconciliation must never write"))
    monkeypatch.setattr(main.TMS,"get_shipment",lambda *args:{"status":"RTO"})
    main.background_tick()
    with main.connection() as db:
        assert db.execute("SELECT status FROM operations WHERE conversation_id=?",(cid,)).fetchone()[0]=="completed"
        assert db.execute("SELECT count(*) FROM shipments WHERE awb='polled'").fetchone()[0]==1


def test_reconciliation_rotates_unmatched_operations(monkeypatch):
    for awb in ("first", "second"):
        cid,_=main.create_conversation({"awb":awb,"reason_code":"CUSTOMER_REFUSED"},"tenant-one")
        with main.connection() as db:
            db.execute("INSERT INTO operations(id,conversation_id,kind,idem_key,status,payload,created_at,attempted_at) VALUES(?,?,?,?,?,?,?,?)",(awb,cid,"rto",awb,"pending","{}",1,1))
    seen=[]
    monkeypatch.setattr(main.TMS,"get_shipment",lambda self,awb:seen.append(awb) or {"status":"NDR"})
    main.reconcile_pending("tenant-one",limit=1)
    main.reconcile_pending("tenant-one",limit=1)
    assert seen==["first","second"]


def test_poll_failure_does_not_skip_reconciliation(monkeypatch):
    monkeypatch.setenv("ENABLE_TMS_POLLING","true")
    monkeypatch.setenv("ENABLE_RECONCILIATION_WORKER","true")
    monkeypatch.setattr(main,"poll_ndrs",lambda key:(_ for _ in ()).throw(RuntimeError("unavailable")))
    calls=[]
    monkeypatch.setattr(main,"reconcile_pending",lambda key:calls.append(key))
    main.background_tick()
    assert calls==["tenant-one"]


def test_shipment_filters_use_tenant_language_and_reason():
    main.create_conversation({"awb":"filter-a","reason_code":"ADDRESS_ISSUE","customer":{"preferred_language":"ta"}},"tenant-one")
    main.create_conversation({"awb":"filter-b","reason_code":"CUSTOMER_REFUSED","customer":{"preferred_language":"hi"}},"tenant-one")
    result=main.shipments(language="ta",reason="ADDRESS_ISSUE",authorization="Bearer operator-secret")
    assert [item["awb"] for item in result["items"]]==["filter-a"]


def test_language_switch_and_tamil_slot():
    assert main.lang("நாளை காலை", "en")=="ta"
    assert main.lang("कल सुबह", "en")=="hi"
    assert main.lang("kal subah", "en")=="hinglish"
    assert main.slot("நாளை காலை")==(1,"morning")
    assert main.slot("நாளை மறுநாள் மாலை")==(2,"evening")


def test_get_retries_429_then_500(monkeypatch):
    request=httpx.Request("GET","https://example.test/test")
    responses=[httpx.Response(429,headers={"Retry-After":"1"},request=request),httpx.Response(500,request=request),httpx.Response(200,json={"ok":True},request=request)]
    delays=[]
    monkeypatch.setattr(main,"wait_for_tms_quota",lambda key:None)
    monkeypatch.setattr(main.time,"sleep",lambda delay:delays.append(delay))
    monkeypatch.setattr(main.random,"uniform",lambda a,b:0)
    monkeypatch.setattr(main.httpx,"request",lambda *args,**kwargs:responses.pop(0))
    assert main.TMS("test").request("GET","/test")=={"ok":True}
    assert delays==[1,2]


def test_uncertain_write_is_not_retried(monkeypatch):
    attempts=[]
    monkeypatch.setattr(main,"wait_for_tms_quota",lambda key:None)
    def timeout(*args,**kwargs):
        attempts.append(1)
        raise httpx.ConnectTimeout("timeout")
    monkeypatch.setattr(main.httpx,"request",timeout)
    with pytest.raises(RuntimeError):main.TMS("test").request("POST","/test",{},"idempotency")
    assert len(attempts)==1


def test_rate_limit_keeps_30_per_minute(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(main, "now", lambda: clock[0])
    monkeypatch.setattr(main.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    for _ in range(31): main.wait_for_tms_quota("tenant-test")
    assert clock[0] >= 160


@pytest.mark.parametrize("kind,shipment", [("rto", {"status":"RTO"}), ("opt_out", {"opted_out":True}), ("cod_to_prepaid", {"payment_mode":"prepaid"}), ("reattempt", {"next_attempt":{"date":"2026-12-26","slot":"morning"}})])
def test_tms_actions_confirm_only_after_readback(monkeypatch, kind, shipment):
    cid, _ = main.create_conversation({"awb":str(uuid.uuid4()),"reason_code":"CUSTOMER_REFUSED"}, "tenant-one")
    calls=[]
    for method in ("confirm_rto","opt_out","set_payment","reattempt"):
        monkeypatch.setattr(main.TMS, method, lambda *args: calls.append(1))
    monkeypatch.setattr(main.TMS, "get_shipment", lambda *args: shipment)
    with main.connection() as db:
        convo=dict(db.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone())
        assert main.operation(db,convo,kind,{"date":"2026-12-26","slot":"morning"} if kind=="reattempt" else {})=="completed"
    assert len(calls)==1


def test_reconciliation_is_read_only(monkeypatch):
    cid,_=main.create_conversation({"awb":str(uuid.uuid4()),"reason_code":"CUSTOMER_REFUSED"},"tenant-one")
    monkeypatch.setattr(main.TMS,"confirm_rto",lambda *a: (_ for _ in ()).throw(RuntimeError("lost")))
    monkeypatch.setattr(main.TMS,"get_shipment",lambda *a:{"status":"NDR"})
    with main.connection() as db:
        convo=dict(db.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone())
        assert main.operation(db,convo,"rto",{})=="pending"
    monkeypatch.setattr(main.TMS,"get_shipment",lambda *a:{"status":"RTO"})
    with main.connection() as db:
        op=db.execute("SELECT * FROM operations WHERE conversation_id=?",(cid,)).fetchone()
        assert main.reconcile_operation(db,op,convo,main.TMS("tenant-one"))=="completed"


def test_unsent_operation_is_not_reconciled_as_success(monkeypatch):
    cid,_=main.create_conversation({"awb":"never-sent","reason_code":"ADDRESS_ISSUE"},"tenant-one")
    monkeypatch.setattr(main.TMS,"pincode",lambda *args:{"valid":True,"serviceable":False})
    with main.connection() as db:
        convo=dict(db.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone())
        assert main.operation(db,convo,"address_update",{"pincode":"123456"})=="pending"
        op=db.execute("SELECT * FROM operations WHERE conversation_id=?",(cid,)).fetchone()
        monkeypatch.setattr(main.TMS,"get_shipment",lambda *args:pytest.fail("unsent operation must not be reconciled"))
        assert main.reconcile_operation(db,op,convo,main.TMS("tenant-one"))=="pending"


def test_metrics_exclude_legacy_unverified_completed_operations():
    cid,_=main.create_conversation({"awb":"legacy-op","reason_code":"CUSTOMER_REFUSED"},"tenant-one")
    with main.connection() as db:
        db.execute("INSERT INTO operations(id,conversation_id,kind,idem_key,status,payload,created_at) VALUES(?,?,?,?,?,?,?)",("legacy",cid,"rto","legacy-key","completed","{}",1))
    assert main.metrics(authorization="Bearer operator-secret")["confirmed_rto"]==0


def test_readonly_tms_refresh_deduplicates_timeline_and_reports_coverage(monkeypatch):
    first,_=main.create_conversation({"awb":"delivered-awb","reason_code":"CUSTOMER_NOT_REACHABLE"},"tenant-one")
    second,_=main.create_conversation({"awb":"pending-awb","reason_code":"ADDRESS_ISSUE"},"tenant-one")
    with main.connection() as db:
        db.execute("INSERT INTO operations(id,conversation_id,kind,idem_key,status,payload,created_at,verified_at) VALUES(?,?,?,?,?,?,?,?)",("confirmed",first,"reattempt","idem","completed","{}",1,1))
    def read(self,awb):
        return {"awb":awb,"status":"DELIVERED" if awb=="delivered-awb" else "NDR","timeline":[{"at":"2026-12-01T10:00:00Z","event":"DELIVERY_FAILED","detail":"test"}]}
    monkeypatch.setattr(main.TMS,"get_shipment",read)
    auth="Bearer operator-secret"
    assert main.refresh_tms(first,authorization=auth)["new_timeline_events"]==1
    assert main.refresh_tms(first,authorization=auth)["new_timeline_events"]==0
    partial=main.metrics(authorization=auth)
    assert partial["observed_shipments"]==1 and partial["delivered"]==1 and partial["rescued_percent"] is None
    assert sum(item["event"]=="TMS: DELIVERY_FAILED" for item in main.conversation_detail(first,authorization=auth)["timeline"])==1
    main.refresh_tms(second,authorization=auth)
    complete=main.metrics(authorization=auth)
    assert complete["observed_shipments"]==2 and complete["rescued_percent"]==50.0
    assert complete["estimated_savings"] is None


def test_reminder_once_then_handoff(monkeypatch):
    monkeypatch.setenv("REMINDER_DELAY_SECONDS","60")
    cid,_=main.create_conversation({"awb":str(uuid.uuid4()),"reason_code":"CUSTOMER_NOT_REACHABLE"},"tenant-one")
    with main.connection() as db: start=db.execute("SELECT updated_at FROM conversations WHERE id=?",(cid,)).fetchone()[0]
    main.run_reminders(start+61);main.run_reminders(start+122);main.run_reminders(start+300)
    with main.connection() as db:
        assert db.execute("SELECT state FROM conversations WHERE id=?",(cid,)).fetchone()[0]=="human_takeover"
        assert db.execute("SELECT count(*) FROM timeline WHERE event='reminder_recorded'").fetchone()[0]==1


def test_stop_during_takeover_prevents_manual_messages(monkeypatch):
    cid,_=main.create_conversation({"awb":str(uuid.uuid4()),"reason_code":"CUSTOMER_NOT_REACHABLE"},"tenant-one")
    monkeypatch.setattr(main.TMS,"opt_out",lambda *a:{})
    monkeypatch.setattr(main.TMS,"get_shipment",lambda *a:{"opted_out":True})
    main.takeover(cid,authorization="Bearer operator-secret")
    main.respond(cid,"STOP")
    from fastapi import HTTPException
    with pytest.raises(HTTPException):main.manual_message(cid,main.Incoming(text="hello"),authorization="Bearer operator-secret")


def test_stop_during_inflight_write_does_not_resume_or_send_automated_reply(monkeypatch):
    import threading
    cid,_=main.create_conversation({"awb":"concurrent-stop","reason_code":"CUSTOMER_NOT_REACHABLE"},"tenant-one")
    proposal={"kind":"reattempt","payload":{"date":"2026-12-28","slot":"morning"}}
    with main.connection() as db:db.execute("UPDATE conversations SET state='awaiting_confirmation',pending=? WHERE id=?",(json.dumps(proposal),cid))
    started=threading.Event();release=threading.Event();results=[]
    def reattempt(*args):
        started.set()
        assert release.wait(5)
    monkeypatch.setattr(main.TMS,"reattempt",reattempt)
    monkeypatch.setattr(main.TMS,"opt_out",lambda *args:{})
    monkeypatch.setattr(main.TMS,"get_shipment",lambda *args:{"opted_out":True,"next_attempt":proposal["payload"]})
    worker=threading.Thread(target=lambda:results.append(main.respond(cid,"yes")))
    worker.start()
    assert started.wait(5)
    assert main.respond(cid,"STOP")
    release.set();worker.join(5)
    assert not worker.is_alive() and results==[[]]
    with main.connection() as db:assert db.execute("SELECT state FROM conversations WHERE id=?",(cid,)).fetchone()[0]=="opted_out"


def test_operator_and_customer_access_are_scoped():
    from fastapi import HTTPException
    cid,_=main.create_conversation({"awb":"private","reason_code":"ADDRESS_ISSUE"},"tenant-one")
    main.create_conversation({"awb":"other","reason_code":"ADDRESS_ISSUE"},"tenant-two")
    with pytest.raises(HTTPException): main.operator_tenant("")
    with pytest.raises(HTTPException): main.operator_tenant("operator-secret")
    auth="Bearer operator-secret"
    data=main.shipments(authorization=auth)
    assert [x["awb"] for x in data["items"]]==["private"]
    with pytest.raises(HTTPException): main.customer_conversation(cid,"")
    token=main.create_customer_token(cid,authorization=auth)["token"]
    with pytest.raises(HTTPException):main.customer_conversation(cid,token)
    assert main.customer_history(cid,authorization=f"Bearer {token}")["messages"]
    with pytest.raises(HTTPException): main.customer_conversation(cid,"Bearer wrong")


def test_awb_cannot_change_tms_query_structure():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):main.EvalStart(awb="AWB&status=closed",tms_api_key="test")


def test_notification_status_records_chat_fetch_not_external_delivery():
    cid,_=main.create_conversation({"awb":"notify","reason_code":"ADDRESS_ISSUE"},"tenant-one")
    auth="Bearer operator-secret"
    assert main.conversation_detail(cid,authorization=auth)["notifications"][0]["status"]=="available"
    token=main.create_customer_token(cid,authorization=auth)["token"]
    main.customer_history(cid,authorization="Bearer "+token)
    notification=main.conversation_detail(cid,authorization=auth)["notifications"][0]
    assert notification["status"]=="fetched" and notification["fetched_at"] is not None


def test_customer_token_expiry_and_rotation(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setenv("CUSTOMER_TOKEN_TTL_SECONDS","60")
    clock=[1000.0]
    monkeypatch.setattr(main,"now",lambda:clock[0])
    cid,_=main.create_conversation({"awb":"expiry","reason_code":"ADDRESS_ISSUE"},"tenant-one")
    first=main.create_customer_token(cid,authorization="Bearer operator-secret")
    assert first["expires_at"]==1060
    main.customer_conversation(cid,"Bearer "+first["token"])
    second=main.create_customer_token(cid,authorization="Bearer operator-secret")
    with pytest.raises(HTTPException):main.customer_conversation(cid,"Bearer "+first["token"])
    clock[0]=1060
    with pytest.raises(HTTPException):main.customer_conversation(cid,"Bearer "+second["token"])


def test_legacy_tokens_are_invalidated_on_migration(tmp_path, monkeypatch):
    import sqlite3
    from fastapi import HTTPException
    database=tmp_path / "legacy.db"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE customer_access (conversation_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL)")
        db.execute("INSERT INTO customer_access VALUES (?,?)",("old",main.hashlib.sha256(b"old-token").hexdigest()))
    monkeypatch.setattr(main,"DB",database)
    main.init_db()
    with pytest.raises(HTTPException):main.customer_conversation("old","Bearer old-token")
def test_eval_hooks_disabled(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "false")

    with pytest.raises(HTTPException) as exc:
        main.eval_message("unknown", main.Incoming(text="hello"))

    assert exc.value.status_code == 404


def test_eval_rejects_normal_conversation(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")

    cid, _ = main.create_conversation(
        {"awb": "normal-test", "reason_code": "ADDRESS_ISSUE"},
        "tenant-one"
    )

    with pytest.raises(HTTPException) as exc:
        main.eval_message(cid, main.Incoming(text="hello"))

    assert exc.value.status_code == 404


def test_eval_accepts_registered_conversation(monkeypatch):
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")

    cid, _ = main.create_conversation(
        {"awb": "eval-test", "reason_code": "ADDRESS_ISSUE"},
        "tenant-one",
        evaluation=True
    )

    monkeypatch.setattr(
        main, "respond",
        lambda cid, text: [{"text": "Test response"}]
    )

    result = main.eval_message(
        cid, main.Incoming(text="hello")
    )

    assert result["messages"] == [{"text": "Test response"}]


def test_eval_cannot_claim_normal_conversation():
    from fastapi import HTTPException

    event = {
        "awb": "protected-test",
        "reason_code": "ADDRESS_ISSUE"
    }

    main.create_conversation(event, "tenant-one")

    with pytest.raises(HTTPException) as exc:
        main.create_conversation(
            event, "tenant-one", evaluation=True
        )

    assert exc.value.status_code == 409


def test_eval_unknown_conversation(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")

    with pytest.raises(HTTPException) as exc:
        main.eval_message(
            "unknown-id", main.Incoming(text="hello")
        )

    assert exc.value.status_code == 404