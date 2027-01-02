"""Same-origin companion page. Pairing key is scoped to pet-only endpoints."""
import hmac
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from . import pet

router = APIRouter(prefix="/pet")
ASSETS = Path(__file__).with_name("pet_assets")

def authorize(req):
    key = pet.pairing_key()
    if not key or not hmac.compare_digest(req.headers.get("authorization",""), "Bearer "+key):
        raise HTTPException(401, "需要桌面精灵配对密钥")

@router.get("/")
def page():
    return FileResponse(ASSETS/"index.html", headers={"Cache-Control":"no-store"})

@router.get("/assets/{name}")
def asset(name: str):
    if name not in {"style.css","app.js"}:
        raise HTTPException(404)
    return FileResponse(ASSETS/name, headers={"Cache-Control":"no-cache"})

@router.get("/pair")
def pair(req: Request):
    # Local Mac only. Host validation prevents DNS rebinding from another origin.
    if not req.client or req.client.host not in {"127.0.0.1","::1"} or req.headers.get("host") not in {"localhost:8765","127.0.0.1:8765","[::1]:8765"} or req.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403,"请在 Mac mini 本机打开 http://127.0.0.1:8765/pet/")
    return JSONResponse({"key":pet.pairing_key()},headers={"Cache-Control":"no-store"})

@router.get("/api/state")
def state(req: Request):
    authorize(req)
    return JSONResponse(pet.update(),headers={"Cache-Control":"no-store"})

class Action(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action: str = Field(max_length=30)
    name: str = Field(default="",max_length=18)
    minutes: str = Field(default="",max_length=2)
    score: str = Field(default="",max_length=5)

@router.post("/api/action")
def action(req: Request, data: Action):
    authorize(req)
    try:
        value=pet.update(**data.model_dump())
    except (ValueError,TypeError) as exc:
        raise HTTPException(422,str(exc))
    return JSONResponse(value,headers={"Cache-Control":"no-store"})

# Separate local-only arming + short-lived hardware-control key. The regular
# pet pairing key never by itself permits actuation from a LAN browser.
from . import robot_ble

def local_mac(req: Request):
    return bool(req.client and req.client.host in {"127.0.0.1","::1"} and
                req.headers.get("host") in {"localhost:8765","127.0.0.1:8765","[::1]:8765"} and
                req.headers.get("sec-fetch-site") != "cross-site")

def require_local(req: Request):
    authorize(req)
    if not local_mac(req):
        raise HTTPException(403,"首次搜索与控制授权须在 Mac mini 本机操作。")

class RobotSelect(BaseModel):
    model_config=ConfigDict(extra="forbid")
    device_id: str = Field(min_length=36,max_length=36)

class RobotAction(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action: str = Field(max_length=30)

@router.get("/robot/status")
def robot_status(req: Request):
    authorize(req)
    return JSONResponse(robot_ble.CONTROLLER.status(local_mac(req)),headers={"Cache-Control":"no-store"})

@router.post("/robot/scan")
def robot_scan(req: Request):
    require_local(req)
    return robot_ble.CONTROLLER.scan()

@router.post("/robot/arm")
def robot_arm(req: Request,data: RobotSelect):
    require_local(req)
    return robot_ble.CONTROLLER.arm(data.device_id)

@router.post("/robot/action")
def robot_action(req: Request,data: RobotAction):
    authorize(req)
    return robot_ble.CONTROLLER.send(data.action,local_mac(req),req.headers.get("x-pet-remote-control",""))

@router.post("/robot/disarm")
def robot_disarm(req: Request):
    authorize(req)
    return robot_ble.CONTROLLER.disarm()
