import json
import time
from fastapi.testclient import TestClient
from stackchan_gateway import pet, robot_ble
from stackchan_gateway.main import app

def test_presets_are_bounded():
    for action,frames in robot_ble.ACTIONS.items():
        assert 0 < len(frames) <= 10
        for f in frames:
            d=json.loads(f["payload"])
            assert 0 <= f["wait_ms"] <= 1500
            if f["kind"]=="motion":
                assert -250 <= d["yawServo"]["angle"] <= 250
                assert 0 <= d["pitchServo"]["angle"] <= 250
                assert "rotate" not in d["yawServo"] and "rotate" not in d["pitchServo"]
                assert 0 < d["yawServo"]["speed"] <= 180
            assert f["kind"] in {"motion","avatar","rgb"}

def test_controller_and_api(monkeypatch,tmp_path):
    monkeypatch.setattr(pet,"KEY",tmp_path/"pet.key")
    c=robot_ble.Controller()
    monkeypatch.setattr(robot_ble,"CONTROLLER",c)
    device_id="12345678-1234-1234-1234-123456789012"
    calls=[]
    def mock(payload,expected_generation=None):
        calls.append(payload)
        if payload["mode"]=="scan":
            return {"ok":True,"devices":[{"id":device_id,"name":"My StackChan","rssi":-45}]}
        if payload["mode"]=="probe":
            return {"ok":True,"capabilities":["avatar","motion","rgb"]}
        return {"ok":True,"writes":len(payload["frames"]),"receipt":"gatt_write_acknowledged"}
    monkeypatch.setattr(c,"_run",mock)
    local=TestClient(app,base_url="http://127.0.0.1:8765",client=("127.0.0.1",4000))
    lan=TestClient(app,base_url="http://192.0.2.10:8765",client=("192.0.2.20",4001))
    headers={"Authorization":"Bearer "+pet.pairing_key()}
    assert local.get("/pet/robot/status").status_code==401
    assert lan.post("/pet/robot/scan",headers=headers).status_code==403
    assert lan.post("/pet/robot/arm",headers=headers,json={"device_id":device_id}).status_code==403
    assert not lan.post("/pet/robot/action",headers=headers,json={"action":"left"}).json()["ok"]
    assert not local.post("/pet/robot/arm",headers=headers,json={"device_id":device_id}).json()["ok"]
    assert local.post("/pet/robot/scan",headers=headers).json()["ok"]
    arm=local.post("/pet/robot/arm",headers=headers,json={"device_id":device_id}).json()
    assert arm["armed"] and arm["remote_key"]
    assert [x["mode"] for x in calls]==["scan","probe"]
    assert "remote_key" not in lan.get("/pet/robot/status",headers=headers).json()
    assert not lan.post("/pet/robot/action",headers=headers,json={"action":"left"}).json()["ok"]
    h={**headers,"X-Pet-Remote-Control":arm["remote_key"]}
    assert lan.post("/pet/robot/action",headers=h,json={"action":"left"}).json()["ok"]
    assert calls[-1]["target"]==device_id
    assert not lan.post("/pet/robot/action",headers=h,json={"action":"rotate"}).json()["ok"]
    assert local.post("/pet/robot/action",headers=headers,json={"action":"happy"}).json()["ok"]
    assert lan.post("/pet/robot/disarm",headers=headers).json()["ok"]
    assert not lan.post("/pet/robot/action",headers=h,json={"action":"left"}).json()["ok"]
    c.target=device_id;c.expires=time.monotonic()-1
    assert not c.send("left",True,"")["ok"]
    assert local.post("/pet/robot/scan",headers={**headers,"Sec-Fetch-Site":"cross-site"}).status_code==403
