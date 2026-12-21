import pytest

from stackchan_gateway.xiaozhi_bridge import validate_endpoint


def test_validate_endpoint_hides_but_accepts_tokenized_url():
    host = validate_endpoint("wss://api.xiaozhi.me/mcp/?token=secret")

    assert host == "api.xiaozhi.me"


@pytest.mark.parametrize(
    "endpoint",
    [
        "",
        "https://api.xiaozhi.me/mcp/?token=secret",
        "wss://api.xiaozhi.me/mcp/",
    ],
)
def test_validate_endpoint_rejects_invalid_values(endpoint):
    with pytest.raises(ValueError):
        validate_endpoint(endpoint)


def test_bridge_status_counts_tools_only_after_matching_list_response(tmp_path, monkeypatch):
    from stackchan_gateway import bridge_status

    path = tmp_path / "bridge-status.json"
    monkeypatch.setattr(bridge_status, "PATH", path)
    snapshot = bridge_status.Snapshot(state="connected")
    snapshot.publish()
    sync = bridge_status.ToolSync(snapshot)
    sync.incoming('{"id": 7, "method": "tools/call", "params": {"secret": "not-for-disk"}}')
    sync.forwarded('{"id": 7, "result": {"tools": []}}')
    assert bridge_status.read(configured=True)["tool_count"] is None
    sync.incoming('{"id": 8, "method": "tools/list"}')
    sync.forwarded('{"id": 9, "result": {"tools": []}}')
    assert bridge_status.read(configured=True)["tool_count"] is None
    sync.forwarded('{"id": 8, "result": {"tools": [{"name":"internal-tool"}]}}')
    assert bridge_status.read(configured=True)["tool_count"] == 1
    assert "not-for-disk" not in path.read_text()
    assert "internal-tool" not in path.read_text()


def test_stale_bridge_connection_is_not_reported_as_online(tmp_path, monkeypatch):
    from stackchan_gateway import bridge_status

    monkeypatch.setattr(bridge_status, "PATH", tmp_path / "bridge-status.json")
    monkeypatch.setattr(bridge_status, "time", lambda: 1000)
    assert bridge_status.read(configured=True) == {"state": "unknown"}
    bridge_status.Snapshot(state="connected", last_pong_at=1000).publish()
    monkeypatch.setattr(bridge_status, "time", lambda: 1000 + bridge_status.STALE_SECONDS + 1)
    assert bridge_status.read(configured=True) == {"state": "stale", "updated_at": 1000}
    assert bridge_status.read(configured=False) == {"state": "unconfigured"}


def test_bridge_diagnostics_requires_token(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from stackchan_gateway import bridge_status
    from stackchan_gateway.main import app

    monkeypatch.setattr(bridge_status, "PATH", tmp_path / "bridge-status.json")
    monkeypatch.setenv("XIAOZHI_MCP_ENDPOINT", "wss://example.org/mcp/?token=never-echo")
    monkeypatch.setenv("STACKCHAN_GATEWAY_TOKEN", "test-gateway-token")
    with TestClient(app) as client:
        assert client.get("/v1/bridge-status").status_code == 401
        response = client.get("/v1/bridge-status", headers={"Authorization": "Bearer test-gateway-token"})
        assert response.json() == {"state": "unknown"}
        assert "never-echo" not in response.text
