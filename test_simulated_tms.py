"""Failure simulations against a local HTTP TMS, never the live sandbox."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import main


@pytest.fixture
def simulated_tms(tmp_path,monkeypatch):
    monkeypatch.setattr(main,"DB",tmp_path/"test.db")
    main.init_db();main.TMS_KEYS.clear()
    state={"writes":0,"address":{},"pincode_requests":0}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send_json(self,status,body,headers=None):
            raw=json.dumps(body).encode();self.send_response(status)
            self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)))
            for key,value in (headers or {}).items():self.send_header(key,value)
            self.end_headers();self.wfile.write(raw)
        def do_GET(self):
            if self.path.startswith("/v1/pincodes/"):
                state["pincode_requests"]+=1
                if state["pincode_requests"]==1:return self.send_json(429,{}, {"Retry-After":"0"})
                return self.send_json(200,{"valid":True,"serviceable":True})
            if self.path.startswith("/v1/shipments/"):return self.send_json(200,{"address":state["address"]})
            self.send_json(404,{})
        def do_POST(self):
            raw=self.rfile.read(int(self.headers.get("Content-Length","0")))
            state["address"]=json.loads(raw);state["writes"]+=1
            self.send_json(500,{"error":"response lost after commit"})
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    monkeypatch.setenv("TMS_BASE_URL",f"http://127.0.0.1:{server.server_port}")
    try:yield state
    finally:server.shutdown();server.server_close();thread.join(5);main.TMS_KEYS.clear()


def test_429_and_lost_write_response_reconcile_without_duplicate(simulated_tms):
    event={"awb":"FAKE-HTTP-1","reason_code":"ADDRESS_ISSUE","address":{"city":"Hyderabad"}}
    cid,_=main.create_conversation(event,"fake-http-key")
    main.respond(cid,"Flat 22 Example Road, near City Library, city Hyderabad, pincode 500032")
    response=main.respond(cid,"yes")
    assert response and simulated_tms["pincode_requests"]==2
    assert simulated_tms["writes"]==1
    with main.connection() as db:
        op=db.execute("SELECT status,verified_at FROM operations WHERE conversation_id=?",(cid,)).fetchone()
        assert op["status"]=="completed" and op["verified_at"] is not None
