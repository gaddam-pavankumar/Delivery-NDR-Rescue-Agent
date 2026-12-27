"""Exercise real HTTP endpoints and SQLite with a local, in-process fake TMS."""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest


@pytest.fixture
def server(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = os.environ.copy()
    env.update({"DATABASE_PATH":str(tmp_path / "e2e.db"), "TMS_API_KEY":"e2e-fake-tenant", "OPERATOR_TOKEN":"e2e-operator", "ENABLE_EVAL_HOOKS":"true"})
    process=subprocess.Popen([sys.executable,"-m","uvicorn","e2e_fake_app:app","--host","127.0.0.1","--port",str(port)],cwd=Path(__file__).parent,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    url=f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            if process.poll() is not None: pytest.fail("test API process exited during startup")
            try:
                if httpx.get(url+"/health",timeout=0.2).status_code==200:break
            except httpx.RequestError:pass
            time.sleep(0.1)
        else: pytest.fail("test API did not start")
        yield url
    finally:
        process.terminate()
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired: process.kill();process.wait(timeout=5)


def test_customer_address_flow_over_http(server):
    operator={"Authorization":"Bearer e2e-operator"}
    with httpx.Client(base_url=server,timeout=5) as client:
        assert client.get("/api/shipments").status_code==401
        response=client.post("/api/ingest",headers=operator,json={"awb":"E2E-AWB","tms_api_key":"e2e-fake-tenant","event":{"reason_code":"ADDRESS_ISSUE","address":{"city":"Hyderabad"}}})
        assert response.status_code==200
        cid=response.json()["conversation_id"]
        token=client.post(f"/api/conversations/{cid}/customer-token",headers=operator).json()["token"]
        customer={"Authorization":f"Bearer {token}"}
        assert client.get(f"/api/chat/{cid}",headers=customer).status_code==200
        response=client.post(f"/api/chat/{cid}/messages",headers=customer,json={"text":"Flat 302 Green Apartments, near Metro Station, city Hyderabad, pincode 500032"})
        assert "confirm" in response.json()["messages"][0]["text"].lower()
        assert client.post(f"/api/chat/{cid}/messages",headers=customer,json={"text":"yes"}).status_code==200
        detail=client.get(f"/api/conversations/{cid}",headers=operator).json()
        assert detail["state"]=="resolved"
        assert detail["operations"][0]["status"]=="completed"
        assert any(event["event"]=="writeback_completed" for event in detail["timeline"])
        assert client.get("/api/shipments",headers=operator).json()["total"]==1


def test_evaluation_hooks_use_same_conversation_engine(server):
    with httpx.Client(base_url=server,timeout=5) as client:
        response=client.post("/api/eval/conversations",json={"awb":"EVAL-AWB","tms_api_key":"e2e-fake-tenant"})
        assert response.status_code==200
        cid=response.json()["conversation_id"]
        assert response.json()["messages"][0]["text"]
        response=client.post(f"/api/eval/conversations/{cid}/messages",json={"text":"Flat 302 Green Apartments, near Metro Station, city Hyderabad, pincode 500032"})
        assert "confirm" in response.json()["messages"][0]["text"].lower()
        assert client.post(f"/api/eval/conversations/{cid}/messages",json={"text":"yes"}).json()["messages"]
        assert client.get(f"/api/conversations/{cid}",headers={"Authorization":"Bearer e2e-operator"}).json()["state"]=="resolved"
