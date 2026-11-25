"""Unit tests for agy-mcp Language Server RPC tools."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from agy_mcp.server import agy_conversations, agy_help, agy_refresh_mcp


@pytest.fixture()
def mock_ls(monkeypatch: pytest.MonkeyPatch):
    captured: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            captured.append(
                {
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": json.loads(raw),
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True, "echo": self.path}).encode("utf-8"))

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host, port = server.server_address
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", f"{host}:{port}")
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "test-csrf-token")
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", "conv-current-123")
    monkeypatch.setenv("ANTIGRAVITY_PROJECT_ID", "proj-current-456")

    try:
        yield captured
    finally:
        server.shutdown()
        server.server_close()


def test_list_and_get_current_conversation(mock_ls: list[dict[str, Any]]) -> None:
    res_list = asyncio.run(agy_conversations("list", page_size=10, tags=["fleet"]))
    assert res_list["success"] is True
    assert mock_ls[0]["path"] == "/product.v1.ConversationService/ListConversations"
    assert mock_ls[0]["headers"]["x-antigravity-csrf-token"] == "test-csrf-token"
    assert mock_ls[0]["headers"]["connect-protocol-version"] == "1"
    assert mock_ls[0]["body"] == {"pageSize": 10, "includeArchived": False, "tags": ["fleet"]}

    res_get = asyncio.run(agy_conversations("get", conversation_id="current"))
    assert res_get["success"] is True
    assert mock_ls[1]["path"] == "/product.v1.ConversationService/GetConversation"
    assert mock_ls[1]["body"] == {"conversationId": "conv-current-123"}


def test_create_and_update_conversation(mock_ls: list[dict[str, Any]]) -> None:
    res_create = asyncio.run(
        agy_conversations(
            "create",
            project_id="current",
            title="Nightly Triage",
            model="flash",
            tags=["automation"],
            prompt="Check git status",
        )
    )
    assert res_create["success"] is True
    assert mock_ls[0]["path"] == "/product.v1.ConversationService/CreateConversation"
    assert mock_ls[0]["body"] == {
        "projectId": "proj-current-456",
        "title": "Nightly Triage",
        "tags": ["automation"],
        "model": "flash",
        "prompt": [{"text": "Check git status"}],
    }

    res_update = asyncio.run(
        agy_conversations("update", conversation_id="current", pinned=True, archived=False)
    )
    assert res_update["success"] is True
    assert mock_ls[1]["path"] == "/product.v1.ConversationService/UpdateConversation"
    assert mock_ls[1]["body"] == {
        "conversationId": "conv-current-123",
        "annotations": {"pinned": True, "archived": False},
    }


def test_delete_requires_confirm(mock_ls: list[dict[str, Any]]) -> None:
    blocked = asyncio.run(agy_conversations("delete", conversation_id="conv-1"))
    assert blocked["success"] is False
    assert len(mock_ls) == 0

    confirmed = asyncio.run(
        agy_conversations("delete", conversation_id="conv-1", confirm_delete=True)
    )
    assert confirmed["success"] is True
    assert mock_ls[0]["path"] == "/product.v1.ConversationService/DeleteConversation"
    assert mock_ls[0]["body"] == {"conversationId": "conv-1"}


def test_refresh_mcp_uses_codeium_csrf_header(mock_ls: list[dict[str, Any]]) -> None:
    res = asyncio.run(agy_refresh_mcp("devcraft"))
    assert res["success"] is True
    assert mock_ls[0]["path"] == "/exa.language_server_pb.LanguageServerService/RefreshMcpServers"
    assert mock_ls[0]["headers"]["x-codeium-csrf-token"] == "test-csrf-token"
    assert mock_ls[0]["body"] == {"serverName": "devcraft"}


def test_missing_env_returns_actionable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTIGRAVITY_LS_ADDRESS", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_CSRF_TOKEN", raising=False)

    res = asyncio.run(agy_conversations("list"))
    assert res["success"] is False
    assert "ANTIGRAVITY_LS_ADDRESS" in res["error"]

    help_info = asyncio.run(agy_help())
    assert help_info["ls_connected"] is False
