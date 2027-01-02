from fastapi.testclient import TestClient
from mewlith import server

AUTH={"X-Mewlith-Token":server.SESSION_TOKEN}

def test_mewpet_capability_local_explicit_only(monkeypatch):
    client=TestClient(server.app)
    monkeypatch.delenv("MEWLITH_MEWPET_EXPERIMENTAL",raising=False)
    path="/api/local/mewpet-preview"
    assert client.get(path).status_code==403
    assert client.get(path,headers=AUTH).json()=={"enabled":False,"native_overlay":False,"desktop_control":False}
    monkeypatch.setenv("MEWLITH_MEWPET_EXPERIMENTAL","1")
    assert client.get(path,headers=AUTH).json()=={"enabled":True,"native_overlay":False,"desktop_control":False}
    lan=TestClient(server.app,client=("192.168.1.10",50000))
    assert lan.get(path,headers=AUTH).status_code in (401,403)
