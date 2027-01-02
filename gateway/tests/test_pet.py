import asyncio
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from stackchan_gateway import pet, tools
from stackchan_gateway.main import app

def isolate(monkeypatch,tmp_path):
    monkeypatch.setattr(pet,"DB",tmp_path/"pet.sqlite3")
    monkeypatch.setattr(pet,"KEY",tmp_path/"pet-pair.key")

def test_shared_state_and_focus(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    client=TestClient(app)
    assert client.get("/pet/").status_code==200
    assert client.get("/pet/assets/app.js").status_code==200
    assert client.get("/pet/pair").status_code==403
    assert client.get("/pet/api/state").status_code==401
    assert client.post("/pet/api/action",json={"action":"feed"}).status_code==401
    header={"Authorization":"Bearer "+pet.pairing_key()}
    result=asyncio.run(tools.execute("play_pet_interact",{"action":"feed"}))
    assert result["xp"]==12 and result["hunger"]==100
    assert client.get("/pet/api/state",headers=header).json()["xp"]==12
    r=client.post("/pet/api/action",headers=header,json={"action":"rename","name":"星星"})
    assert r.status_code==200
    assert asyncio.run(tools.execute("play_pet_status",{}))["name"]=="星星"
    start=1700000000000
    # use independent controlled clock and state for timer
    monkeypatch.setattr(pet,"DB",tmp_path/"timer.sqlite3")
    s=pet.update("focus-start",minutes="1",now=start)
    assert s["timer"]["end"]==start+60000
    s=pet.update("focus-pause",now=start+20000)
    assert s["timer"]["remaining"]==40000
    s=pet.update("focus-start",now=start+30000)
    assert s["timer"]["end"]==start+70000
    with ThreadPoolExecutor(8) as pool:
        results=list(pool.map(lambda _:pet.update(now=start+70001), range(12)))
    assert all(r["xp"]==10 and r["focusCount"]==1 for r in results)
    assert pet.update(now=start+90000)["xp"]==10

def test_invalid_operations(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    client=TestClient(app)
    h={"Authorization":"Bearer "+pet.pairing_key()}
    assert client.post("/pet/api/action",headers=h,json={"action":"focus-start","minutes":"99"}).status_code==422
    assert client.post("/pet/api/action",headers=h,json={"action":"rename","name":"\n"}).status_code==422
    assert client.post("/pet/api/action",headers=h,json={"action":"reset"}).status_code==422
    assert client.get("/pet/api/state",headers=h).json()["xp"]==0
