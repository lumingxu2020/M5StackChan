"""Explicitly armed, local-only StackChan Dance BLE adapter. No cloud, firmware or config writes."""
from __future__ import annotations

import hmac
import json
import secrets
import subprocess
import threading
import time
from pathlib import Path

HELPER = Path(__file__).resolve().parents[1] / "data/StackChanBLE.app/Contents/MacOS/StackChanBLE"
ARM_SECONDS = 1800
SCAN_SECONDS = 120

def frame(kind, payload, wait=0):
    return {"kind": kind, "payload": json.dumps(payload, separators=(",", ":")), "wait_ms": wait}

def motion(yaw, pitch, wait=0):
    if not -250 <= yaw <= 250 or not 0 <= pitch <= 250:
        raise ValueError("Out of safe preset range")
    return frame("motion", {"type":"bleMotion", "yawServo":{"angle":yaw,"speed":180},
                 "pitchServo":{"angle":pitch,"speed":180}}, wait)

def avatar(eye, mouth, rotation=0):
    def item(weight, rot=0):
        return {"x":0,"y":0,"rotation":rot,"weight":weight,"size":0}
    return frame("avatar", {"type":"bleAvatar","leftEye":item(eye,rotation),
                 "rightEye":item(eye,-rotation),"mouth":item(mouth)})

def rgb(color):
    return frame("rgb", {"leftRgbColor":color,"rightRgbColor":color,
                         "leftRgbDuration":0.3,"rightRgbDuration":0.3})

# Finite positions only; no continuous rotate, raw hardware/config writes, or unbounded choreography.
ACTIONS = {
    "left":[motion(200,0)],"right":[motion(-200,0)],"up":[motion(0,200)],
    "down":[motion(0,0)],"center":[motion(0,0)],
    "nod":[motion(0,150,1000),motion(0,0)],
    "happy":[avatar(82,65)],"sleepy":[avatar(18,0)],"angry":[avatar(60,10,200)],
    "neutral":[avatar(100,0)],
    "blue":[rgb("#1675AA")],"pink":[rgb("#AC2366")],"green":[rgb("#239755")],
    "warm":[rgb("#A67323")],"off":[rgb("#000000")],
    "dance":[rgb("#1675AA"),avatar(85,65),motion(150,0,1200),
             rgb("#AC2366"),motion(-150,0,1200),motion(0,150,1000),
             motion(0,0,800),rgb("#000000"),avatar(100,0)]
}

class Controller:
    def __init__(self):
        self.lock=threading.RLock()
        self.proc=None
        self.busy=False
        self.generation=0
        self.devices={}
        self.scanned_at=0
        self.target=None
        self.device_name=""
        self.expires=0
        self.control_key=""
        self.last="尚未选择设备"

    def _run(self, payload, expected_generation=None):
        if not HELPER.exists():
            return {"ok":False,"error":"Mac 蓝牙助手未安装。"}
        with self.lock:
            if expected_generation is not None and expected_generation != self.generation:
                return {"ok":False,"error":"已解除授权。"}
            if payload.get("mode")=="send" and (self.target != payload.get("target") or time.monotonic()+21 >= self.expires):
                return {"ok":False,"error":"控制授权即将结束，请重新授权。"}
            if self.busy:
                return {"ok":False,"error":"另一个蓝牙操作正在进行。"}
            self.busy=True
            generation=self.generation
            try:
                self.proc=subprocess.Popen([str(HELPER)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            except OSError:
                self.busy=False
                return {"ok":False,"error":"无法启动 Mac 蓝牙助手。"}
            process=self.proc
        try:
            stdout,_=process.communicate(json.dumps(payload).encode(),timeout=21)
            if process.returncode:
                result={"ok":False,"error":"蓝牙助手未正常退出。请检查 Mac 蓝牙授权及 Dance 模式。"}
            else:
                result=json.loads(stdout)
                if not isinstance(result,dict) or not isinstance(result.get("ok"),bool):
                    raise ValueError()
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            result={"ok":False,"error":"蓝牙超时，已停止后续指令。"}
        except (ValueError,UnicodeError):
            result={"ok":False,"error":"蓝牙助手未返回有效结果。"}
        finally:
            with self.lock:
                self.proc=None
                self.busy=False
        with self.lock:
            if generation!=self.generation:
                return {"ok":False,"error":"已解除控制，后续动作取消。"}
        return result

    def status(self, local=False):
        with self.lock:
            active=bool(self.target and time.monotonic()<self.expires)
            response={"armed":active,"busy":self.busy,"device":self.device_name if active else "",
                      "expires_in":max(0,int(self.expires-time.monotonic())) if active else 0,
                      "last":self.last,"local":local,"helper":HELPER.exists()}
            if local and active:
                response["remote_key"]=self.control_key
            return response

    def scan(self):
        with self.lock:
            if self.target and time.monotonic()<self.expires:
                return {"ok":False,"error":"先解除当前控制，再搜索。"}
        result=self._run({"mode":"scan"})
        with self.lock:
            self.devices={}
            if result.get("ok"):
                self.devices={d["id"]:d for d in result.get("devices",[]) if isinstance(d,dict) and isinstance(d.get("id"),str)}
                self.scanned_at=time.monotonic()
            self.last="搜索完成，请选择自己的机器人。" if result.get("ok") else result.get("error","搜索失败")
        return result

    def arm(self, device_id):
        with self.lock:
            if self.target and time.monotonic()<self.expires:
                return {"ok":False,"error":"先解除当前控制。"}
            device=self.devices.get(device_id)
            if not device or time.monotonic()-self.scanned_at>SCAN_SECONDS:
                return {"ok":False,"error":"请重新搜索并选择自己的机器人。"}
            generation=self.generation
        result=self._run({"mode":"probe","target":device_id}, generation)
        with self.lock:
            if result.get("ok") and generation==self.generation:
                self.target=device_id
                self.device_name=str(device.get("name","StackChan"))[:80]
                self.control_key=secrets.token_urlsafe(24)
                self.expires=time.monotonic()+ARM_SECONDS
                self.last="已验证原厂 BLE 特征，30 分钟控制授权已开启。"
                return {"ok":True,**self.status(local=True)}
            self.last=result.get("error","设备验证未完成")
            return {"ok":False,"error":self.last}

    def send(self, action, local, key):
        with self.lock:
            if action not in ACTIONS:
                return {"ok":False,"error":"不支持的操作。"}
            if not self.target or time.monotonic()>=self.expires:
                return {"ok":False,"error":"请先在 Mac mini 本机选择设备并开启控制。"}
            if not local and not hmac.compare_digest(key,self.control_key):
                return {"ok":False,"error":"手机需输入独立的机器人控制密钥。"}
            payload={"mode":"send","target":self.target,"frames":ACTIONS[action]}
            generation=self.generation
        result=self._run(payload, generation)
        with self.lock:
            self.last=("蓝牙已确认写入；请观察实体动作。" if result.get("ok")
                       else result.get("error","蓝牙发送失败"))
        return result

    def disarm(self):
        with self.lock:
            self.generation+=1
            self.target=None
            self.device_name=""
            self.control_key=""
            self.expires=0
            self.last="已解除授权；不再发送后续动作。"
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
            return {"ok":True,**self.status()}

CONTROLLER=Controller()
