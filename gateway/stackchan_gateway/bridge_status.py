"""Local, credential-free status shared by the XiaoZhi bridge and Gateway."""
from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path
from time import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

PATH = Path(__file__).resolve().parents[1] / "data" / "bridge-status.json"
HEARTBEAT_SECONDS = 15
PONG_TIMEOUT_SECONDS = 10
STALE_SECONDS = 50
LOGGER = logging.getLogger(__name__)


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="ignore")
    state: Literal["connecting", "connected", "retrying", "stopped"]
    updated_at: float = 0
    last_pong_at: float | None = None
    tools_synced_at: float | None = None
    tool_count: int | None = Field(default=None, ge=0)
    retry_at: float | None = None
    reason: Literal["timeout", "network", "rejected", "disconnected", "bridge_error"] | None = None

    def publish(self) -> None:
        self.updated_at = time()
        try:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=PATH.parent, prefix=".bridge-", delete=False
            ) as file:
                temp = Path(file.name)
                try:
                    file.write(self.model_dump_json())
                    file.close()
                    temp.replace(PATH)
                finally:
                    temp.unlink(missing_ok=True)
        except OSError:
            LOGGER.warning("Could not write bridge status")


def read(*, configured: bool) -> dict:
    if not configured:
        return {"state": "unconfigured"}
    try:
        snapshot = Snapshot.model_validate_json(PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValidationError):
        return {"state": "unknown"}
    payload = snapshot.model_dump()
    if snapshot.state != "stopped" and time() - snapshot.updated_at > STALE_SECONDS:
        return {"state": "stale", "updated_at": snapshot.updated_at}
    return payload


class ToolSync:
    """Observe the latest tools/list round trip without retaining message contents."""
    def __init__(self, snapshot: Snapshot):
        self.snapshot = snapshot
        self.list_request_id: str | int | None = None

    def incoming(self, message: str) -> None:
        try:
            request = json.loads(message)
        except ValueError:
            return
        if isinstance(request, dict) and request.get("method") == "tools/list":
            request_id = request.get("id")
            if type(request_id) in (str, int):
                self.list_request_id = request_id

    def forwarded(self, message: str) -> None:
        if self.list_request_id is None:
            return
        try:
            reply = json.loads(message)
        except ValueError:
            return
        if not isinstance(reply, dict) or reply.get("id") != self.list_request_id:
            return
        self.list_request_id = None
        result = reply.get("result")
        if isinstance(result, dict) and isinstance(result.get("tools"), list):
            self.snapshot.tool_count = len(result["tools"])
            self.snapshot.tools_synced_at = time()
            self.snapshot.publish()
