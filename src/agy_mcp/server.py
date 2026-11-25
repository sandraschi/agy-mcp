"""FastMCP server for Antigravity IDE - skills, config, sessions, providers."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Literal

from fastmcp import FastMCP

log = logging.getLogger(__name__)

_AGENTS_DIR = Path(os.getenv("AGENTS_DIR", os.path.expanduser("~/.agents")))
_SKILLS_DIR = _AGENTS_DIR / "skills"
_LOCK_FILE = _AGENTS_DIR / ".skill-lock.json"
_CONFIG_FILE = _AGENTS_DIR / "config.json"

mcp = FastMCP(
    "agy-mcp",
    instructions="MCP server for Antigravity IDE - manage skills, config, providers, and agent sessions.",
    version="0.1.0",
)

_READ_ONLY = {"readonly": True}
_MUTATING = {}


def _read_lock() -> dict:
    if not _LOCK_FILE.is_file():
        return {"skills": {}, "version": 0}
    try:
        return json.loads(_LOCK_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"skills": {}, "version": 0}


def _write_lock(data: dict) -> bool:
    try:
        _LOCK_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return True
    except OSError:
        return False


# ── Skills: Read ──────────────────────────────────────────────────────────────


@mcp.tool(annotations=_READ_ONLY)
async def agy_list_skills(ctx: Any = None) -> dict:
    """List all installed Antigravity agent skills with source info.

    Scans ~/.agents/skills/ and merges metadata from .skill-lock.json.

    ## Return Format
    {"skills": [{"name": str, "source": str, "source_type": str}], "count": int}
    """
    if not _SKILLS_DIR.is_dir():
        return {"skills": [], "count": 0}
    lock = _read_lock()
    skills = []
    for entry in sorted(_SKILLS_DIR.iterdir()):
        if entry.is_dir() and (entry / "SKILL.md").is_file():
            meta = lock.get("skills", {}).get(entry.name, {})
            skills.append(
                {
                    "name": entry.name,
                    "source": meta.get("source", ""),
                    "source_type": meta.get("sourceType", "local"),
                }
            )
    return {"skills": skills, "count": len(skills)}


@mcp.tool(annotations=_READ_ONLY)
async def agy_read_skill(skill_name: str, ctx: Any = None) -> dict:
    """Read a skill's full SKILL.md content.

    ## Return Format
    {"name": str, "content": str, "meta": dict}

    ## Examples
    agy_read_skill("python-expert")
    """
    skill_file = _SKILLS_DIR / skill_name / "SKILL.md"
    if not skill_file.is_file():
        return {"error": f"Skill '{skill_name}' not found", "skills_dir": str(_SKILLS_DIR)}
    lock = _read_lock()
    return {
        "name": skill_name,
        "content": skill_file.read_text(encoding="utf-8"),
        "meta": lock.get("skills", {}).get(skill_name, {}),
    }


@mcp.tool(annotations=_READ_ONLY)
async def agy_search_skills(query: str, ctx: Any = None) -> dict:
    """Search across all installed skill names and content.

    ## Return Format
    {"results": [{"name": str, "match": str}], "count": int}

    ## Examples
    agy_search_skills("python")
    agy_search_skills("docker")
    """
    query_lower = query.lower()
    results = []
    if not _SKILLS_DIR.is_dir():
        return {"results": [], "count": 0}
    for entry in sorted(_SKILLS_DIR.iterdir()):
        skill_file = entry / "SKILL.md"
        if not (entry.is_dir() and skill_file.is_file()):
            continue
        if query_lower in entry.name.lower():
            results.append({"name": entry.name, "match": "name"})
            continue
        try:
            content = skill_file.read_text(encoding="utf-8").lower()
            if query_lower in content:
                results.append({"name": entry.name, "match": "content"})
        except OSError:
            pass
    return {"results": results, "count": len(results)}


# ── Skills: Write ─────────────────────────────────────────────────────────────


@mcp.tool(annotations=_MUTATING)
async def agy_install_skill(skill_name: str, content: str, ctx: Any = None) -> dict:
    """Create or update a skill by writing its SKILL.md.

    Also registers the skill in .skill-lock.json as a local skill.

    ## Return Format
    {"success": bool, "name": str}

    ## Examples
    agy_install_skill("my-skill", "# My Skill\\n\\nBe helpful and concise.")
    """
    path = _SKILLS_DIR / skill_name
    path.mkdir(parents=True, exist_ok=True)
    (path / "SKILL.md").write_text(content, encoding="utf-8")
    # Register in lock file
    lock = _read_lock()
    lock["skills"][skill_name] = {
        "source": "local",
        "sourceType": "local",
        "installedAt": str(__import__("datetime").datetime.now().isoformat()),
    }
    _write_lock(lock)
    return {"success": True, "name": skill_name}


@mcp.tool(annotations=_MUTATING)
async def agy_delete_skill(skill_name: str, ctx: Any = None) -> dict:
    """Permanently remove an installed skill.

    ## Return Format
    {"success": bool, "name": str}

    ## Examples
    agy_delete_skill("old-skill")
    """
    path = _SKILLS_DIR / skill_name
    if not path.is_dir():
        return {"success": False, "error": f"Skill '{skill_name}' not found"}
    import shutil

    try:
        shutil.rmtree(path)
        lock = _read_lock()
        lock["skills"].pop(skill_name, None)
        _write_lock(lock)
        return {"success": True, "name": skill_name}
    except OSError as e:
        return {"success": False, "error": str(e)}


# ── Config ────────────────────────────────────────────────────────────────────


@mcp.tool(annotations=_READ_ONLY)
async def agy_get_config(ctx: Any = None) -> dict:
    """Read the full Antigravity configuration.

    ## Return Format
    {"config": dict, "path": str}
    """
    if not _CONFIG_FILE.is_file():
        return {"config": {}, "path": str(_CONFIG_FILE)}
    try:
        data = json.loads(_CONFIG_FILE.read_text(encoding="utf-8"))
        return {"config": data, "path": str(_CONFIG_FILE)}
    except (json.JSONDecodeError, OSError) as e:
        return {"error": f"Failed to read config: {e}"}


@mcp.tool(annotations=_MUTATING)
async def agy_set_config(key: str, value: str, ctx: Any = None) -> dict:
    """Set a configuration value in Antigravity config.json.

    Creates the config file if it doesn't exist.

    ## Return Format
    {"success": bool, "key": str, "value": any}

    ## Examples
    agy_set_config("default_model", "claude-sonnet-4-6")
    """
    try:
        value_converted: Any = int(value)
    except (ValueError, TypeError):
        try:
            value_converted = float(value)
        except (ValueError, TypeError):
            value_converted = value
    current = {}
    if _CONFIG_FILE.is_file():
        try:
            current = json.loads(_CONFIG_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    current[key] = value_converted
    _CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    _CONFIG_FILE.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return {"success": True, "key": key, "value": value_converted}


# ── Provider info ─────────────────────────────────────────────────────────────


@mcp.tool(annotations=_READ_ONLY)
async def agy_list_providers(ctx: Any = None) -> dict:
    """List configured LLM providers from Antigravity config.

    Reads the providers section from config.json.

    ## Return Format
    {"providers": [{"name": str}], "count": int}
    """
    if not _CONFIG_FILE.is_file():
        return {"providers": [], "count": 0}
    try:
        data = json.loads(_CONFIG_FILE.read_text(encoding="utf-8"))
        providers = data.get("providers", data.get("llm", {}).get("providers", {}))
        if isinstance(providers, dict):
            return {"providers": [{"name": k} for k in providers], "count": len(providers)}
        return {"providers": [], "count": 0}
    except (json.JSONDecodeError, OSError):
        return {"providers": [], "count": 0}


# ── Skill Lock / Marketplace ──────────────────────────────────────────────────


@mcp.tool(annotations=_READ_ONLY)
async def agy_skill_lock_status(ctx: Any = None) -> dict:
    """Read the .skill-lock.json to see installed skill sources and versions.

    ## Return Format
    {"version": int, "skills": [{"name": str, "source": str, "source_type": str}], "count": int}
    """
    lock = _read_lock()
    skills = [{"name": k, **v} for k, v in lock.get("skills", {}).items()]
    return {"version": lock.get("version", 0), "skills": skills, "count": len(skills)}


@mcp.tool(annotations=_MUTATING)
async def agy_install_skill_from_github(repo: str, skill_path: str = "", ctx: Any = None) -> dict:
    """Install a skill directly from a GitHub repository.

    Clones the repo temporarily and extracts the skill directory.

    ## Return Format
    {"success": bool, "repo": str, "skill_name": str}

    ## Examples
    agy_install_skill_from_github("sandraschi/python-expert")
    agy_install_skill_from_github("sandraschi/mcp-central-docs", "skills/fleet-expert")
    """
    import shutil
    import tempfile

    repo_name = repo.split("/")[-1].replace(".git", "")
    skill_name = skill_path.split("/")[-1] if skill_path else repo_name
    dest = _SKILLS_DIR / skill_name

    tmpdir = tempfile.mkdtemp()
    try:
        # git clone blocks up to 60s — never on the event loop.
        await asyncio.to_thread(
            subprocess.run,
            ["git", "clone", f"https://github.com/{repo}.git", str(tmpdir / "repo")],
            capture_output=True,
            timeout=60,
            check=True,
        )
        src = Path(str(tmpdir / "repo" / skill_path)) if skill_path else Path(str(tmpdir / "repo"))
        src_skill = src / "SKILL.md" if src.is_dir() else src
        if src_skill.is_file():
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src_skill), str(dest / "SKILL.md"))
            lock = _read_lock()
            lock["skills"][skill_name] = {
                "source": repo,
                "sourceType": "github",
                "sourceUrl": f"https://github.com/{repo}.git",
                "installedAt": str(__import__("datetime").datetime.now().isoformat()),
            }
            _write_lock(lock)
            shutil.rmtree(tmpdir, ignore_errors=True)
            return {"success": True, "repo": repo, "skill_name": skill_name}
        shutil.rmtree(tmpdir, ignore_errors=True)
        return {"success": False, "error": f"No SKILL.md found in {repo}/{skill_path}"}
    except Exception as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        return {"success": False, "error": str(e)}


# ── Version ───────────────────────────────────────────────────────────────────


@mcp.tool(annotations=_READ_ONLY)
async def agy_version(ctx: Any = None) -> dict:
    """Get the installed Antigravity CLI version.

    ## Return Format
    {"version": str, "path": str}
    """
    for candidate in ["agy", "antigravity"]:
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                [candidate, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                return {"version": result.stdout.strip(), "path": candidate}
        except FileNotFoundError:
            continue
    return {"version": "unknown", "path": "not found in PATH"}


# ── Language Server RPC (Conversations & MCP Hot-Reload) ──────────────────────


def _ls_rpc_sync(
    service: str,
    method: str,
    payload: dict[str, Any],
    *,
    csrf_header: str = "x-antigravity-csrf-token",
    connect_protocol: bool = True,
    timeout: float = 15.0,
) -> dict[str, Any]:
    address = os.getenv("ANTIGRAVITY_LS_ADDRESS", "").strip()
    token = os.getenv("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not address or not token:
        return {
            "success": False,
            "error": (
                "ANTIGRAVITY_LS_ADDRESS and ANTIGRAVITY_CSRF_TOKEN must be set in the server "
                "environment (inherited automatically when agy-mcp is launched by Antigravity)."
            ),
        }

    url = f"http://{address}/{service}/{method}"
    headers = {
        "Content-Type": "application/json",
        csrf_header: token,
    }
    if connect_protocol:
        headers["Connect-Protocol-Version"] = "1"

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8").strip()
            data = json.loads(raw) if raw else {}
            return {"success": True, "data": data}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace").strip()
        return {"success": False, "status": e.code, "error": detail or str(e)}
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
        return {"success": False, "error": str(e)}


def _resolve_id(value: str | None, env_var: str) -> str | None:
    if value == "current":
        return os.getenv(env_var, "").strip() or None
    return value


@mcp.tool(annotations=_MUTATING)
async def agy_conversations(
    operation: Literal["list", "get", "create", "update", "delete"],
    conversation_id: str | None = None,
    project_id: str | None = None,
    environment_id: str | None = None,
    title: str | None = None,
    tags: list[str] | None = None,
    model: str | None = None,
    prompt: str | None = None,
    archived: bool | None = None,
    pinned: bool | None = None,
    starred: bool | None = None,
    conversation_group_id: str | None = None,
    parent_conversation_id: str | None = None,
    include_archived: bool = False,
    page_size: int = 20,
    page_token: str | None = None,
    confirm_delete: bool = False,
    ctx: Any = None,
) -> dict[str, Any]:
    """Manage local Antigravity conversations via product.v1.ConversationService.

    Requires ANTIGRAVITY_LS_ADDRESS and ANTIGRAVITY_CSRF_TOKEN in the environment
    (automatically provided when agy-mcp is launched by Antigravity).

    Operations:
    - list: List conversations (filter by project_id, parent_conversation_id, tags, include_archived).
    - get: Fetch metadata, annotations, and runState for conversation_id (or "current").
    - create: Create a conversation (optional project_id="current", title, tags, model, prompt).
    - update: Patch annotations (title, archived, pinned, starred, tags, conversation_group_id).
    - delete: Permanently delete conversation_id (requires confirm_delete=True).

    ## Examples
    agy_conversations("list", page_size=20, include_archived=False)
    agy_conversations("get", conversation_id="current")
    agy_conversations("update", conversation_id="current", title="Fleet Audit", pinned=True)
    agy_conversations("create", project_id="current", title="Triage", model="flash", prompt="Check git status")
    """
    cid = _resolve_id(conversation_id, "ANTIGRAVITY_CONVERSATION_ID")
    pid = _resolve_id(project_id, "ANTIGRAVITY_PROJECT_ID")

    if operation == "list":
        payload: dict[str, Any] = {
            "pageSize": max(1, min(page_size, 100)),
            "includeArchived": include_archived,
        }
        if pid is not None:
            payload["projectId"] = pid
        if parent_conversation_id is not None:
            payload["parentConversationId"] = parent_conversation_id
        if tags:
            payload["tags"] = tags
        if page_token:
            payload["pageToken"] = page_token
        return await asyncio.to_thread(
            _ls_rpc_sync, "product.v1.ConversationService", "ListConversations", payload
        )

    if operation == "get":
        if not cid:
            return {"success": False, "error": "conversation_id is required (or pass 'current')"}
        return await asyncio.to_thread(
            _ls_rpc_sync,
            "product.v1.ConversationService",
            "GetConversation",
            {"conversationId": cid},
        )

    if operation == "create":
        payload = {}
        if pid is not None:
            payload["projectId"] = pid
        if environment_id is not None:
            if not pid:
                return {"success": False, "error": "project_id is required when environment_id is set"}
            payload["environmentId"] = environment_id
        if title is not None:
            payload["title"] = title
        if tags is not None:
            payload["tags"] = tags
        if model is not None:
            payload["model"] = model
        if prompt:
            payload["prompt"] = [{"text": prompt}]
        return await asyncio.to_thread(
            _ls_rpc_sync, "product.v1.ConversationService", "CreateConversation", payload
        )

    if operation == "update":
        if not cid:
            return {"success": False, "error": "conversation_id is required (or pass 'current')"}
        annotations: dict[str, Any] = {}
        if title is not None:
            annotations["title"] = title
        if archived is not None:
            annotations["archived"] = archived
        if pinned is not None:
            annotations["pinned"] = pinned
        if starred is not None:
            annotations["starred"] = starred
        if tags is not None:
            annotations["tags"] = tags
        if conversation_group_id is not None:
            annotations["conversationGroupId"] = conversation_group_id
        if not annotations:
            return {"success": False, "error": "At least one annotation field must be provided"}
        return await asyncio.to_thread(
            _ls_rpc_sync,
            "product.v1.ConversationService",
            "UpdateConversation",
            {"conversationId": cid, "annotations": annotations},
        )

    if operation == "delete":
        if not cid:
            return {"success": False, "error": "conversation_id is required"}
        if not confirm_delete:
            return {
                "success": False,
                "error": (
                    "Permanent deletion is irreversible. Pass confirm_delete=True to delete, "
                    "or use operation='update' with archived=True to hide safely."
                ),
            }
        return await asyncio.to_thread(
            _ls_rpc_sync,
            "product.v1.ConversationService",
            "DeleteConversation",
            {"conversationId": cid},
        )

    return {"success": False, "error": f"Unsupported operation: {operation}"}


@mcp.tool(annotations=_MUTATING)
async def agy_refresh_mcp(server_name: str, ctx: Any = None) -> dict[str, Any]:
    """Hot-restart a single MCP server in the running Antigravity language server.

    Calls exa.language_server_pb.LanguageServerService/RefreshMcpServers so you can
    reload a rebuilt MCP server without restarting Antigravity. For plugin servers,
    use the namespaced name '<plugin>_<server>'.

    ## Examples
    agy_refresh_mcp("devcraft")
    agy_refresh_mcp("tasks_tasks")
    """
    name = server_name.strip()
    if not name:
        return {"success": False, "error": "server_name is required"}
    return await asyncio.to_thread(
        _ls_rpc_sync,
        "exa.language_server_pb.LanguageServerService",
        "RefreshMcpServers",
        {"serverName": name},
        csrf_header="x-codeium-csrf-token",
        connect_protocol=False,
    )


# ── Help ──────────────────────────────────────────────────────────────────────


@mcp.tool(annotations=_READ_ONLY)
async def agy_help(ctx: Any = None) -> dict:
    """Show all available agy-mcp tools and usage."""
    return {
        "tools": [
            {"name": "agy_list_skills", "description": "List installed skills with source info"},
            {"name": "agy_read_skill", "description": "Read a skill's content"},
            {"name": "agy_search_skills", "description": "Search skill names and content"},
            {"name": "agy_install_skill", "description": "Create or update a skill"},
            {"name": "agy_delete_skill", "description": "Remove a skill"},
            {"name": "agy_get_config", "description": "Read full Antigravity config"},
            {"name": "agy_set_config", "description": "Set a config value"},
            {"name": "agy_list_providers", "description": "List configured LLM providers"},
            {"name": "agy_skill_lock_status", "description": "Read skill lock metadata"},
            {
                "name": "agy_install_skill_from_github",
                "description": "Install skill from GitHub repo",
            },
            {"name": "agy_version", "description": "Get AGY CLI version"},
            {
                "name": "agy_conversations",
                "description": "CRUD on local Antigravity conversations via ConversationService",
            },
            {
                "name": "agy_refresh_mcp",
                "description": "Hot-restart a single MCP server in Antigravity",
            },
        ],
        "skills_dir": str(_SKILLS_DIR),
        "config_dir": str(_AGENTS_DIR),
        "ls_connected": bool(
            os.getenv("ANTIGRAVITY_LS_ADDRESS") and os.getenv("ANTIGRAVITY_CSRF_TOKEN")
        ),
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    mcp.run()


if __name__ == "__main__":
    main()
