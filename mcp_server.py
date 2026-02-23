"""
Funkytown MCP Server — Claude Code Bridge
==========================================

Thin MCP server that translates Claude Code tool calls into HTTP requests
to the running bot's API server (localhost:8377).

Launch: Claude Code starts this as a stdio subprocess via .mcp.json config.

Requirements:
    pip install mcp httpx
"""

import argparse
import asyncio
import base64
import json
import os
import sys
from typing import Optional

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, ImageContent, Tool

# Target bot API — override via --host CLI arg or FUNKYTOWN_HOST env var
_default_host = os.environ.get("FUNKYTOWN_HOST", "127.0.0.1")
_default_port = os.environ.get("FUNKYTOWN_PORT", "8377")
BOT_API_URL = f"http://{_default_host}:{_default_port}"
TIMEOUT = httpx.Timeout(10.0, read=30.0)

server = Server("funkytown")


async def _get(path: str, params: dict = None) -> dict:
    """Make GET request to bot API."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.get(f"{BOT_API_URL}{path}", params=params)
        r.raise_for_status()
        return r.json()


async def _post(path: str, json_body: dict = None) -> dict:
    """Make POST request to bot API."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(f"{BOT_API_URL}{path}", json=json_body or {})
        r.raise_for_status()
        return r.json()


async def _get_screenshot_b64(region: str = None, quality: int = 80) -> dict:
    """Get screenshot as base64 from bot API."""
    params = {"quality": str(quality)}
    if region:
        params["region"] = region
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.get(
            f"{BOT_API_URL}/screenshot",
            params=params,
            headers={"Accept": "application/json"},
        )
        r.raise_for_status()
        return r.json()


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------

@server.list_tools()
async def list_tools():
    return [
        Tool(
            name="capture_screenshot",
            description="Capture a screenshot of the game window. Returns a JPEG image. Optionally crop to a region.",
            inputSchema={
                "type": "object",
                "properties": {
                    "region": {
                        "type": "string",
                        "description": "Optional crop region as 'x,y,w,h' in frame coordinates",
                    },
                    "quality": {
                        "type": "integer",
                        "description": "JPEG quality 1-100 (default 80)",
                        "default": 80,
                    },
                },
            },
        ),
        Tool(
            name="get_bot_status",
            description="Get current bot state, player position, routine info, and capture status.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="read_logs",
            description="Read recent log output from the bot's session log.",
            inputSchema={
                "type": "object",
                "properties": {
                    "lines": {
                        "type": "integer",
                        "description": "Number of recent lines to return (default 50, max 5000)",
                        "default": 50,
                    },
                },
            },
        ),
        Tool(
            name="send_key",
            description="Send a keyboard input to the game via Interception driver. Key names: 'a'-'z', '0'-'9', 'space', 'enter', 'esc', 'left', 'right', 'up', 'down', 'f1'-'f12', etc.",
            inputSchema={
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "Key name to press"},
                    "count": {"type": "integer", "description": "Number of presses (default 1)", "default": 1},
                    "duration": {"type": "number", "description": "Key hold duration in seconds (default 0.05)", "default": 0.05},
                },
                "required": ["key"],
            },
        ),
        Tool(
            name="send_click",
            description="Click at screen coordinates via Interception driver.",
            inputSchema={
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "Screen X coordinate"},
                    "y": {"type": "integer", "description": "Screen Y coordinate"},
                    "button": {"type": "string", "description": "'left' or 'right' (default 'left')", "default": "left"},
                    "clicks": {"type": "integer", "description": "Number of clicks (default 1)", "default": 1},
                    "frame_coords": {"type": "boolean", "description": "If true, x/y are frame coordinates (auto-converted to screen)", "default": False},
                    "method": {"type": "string", "description": "'interception' (default) or 'win32' (SetCursorPos + mouse_event, works on Hyper-V)", "default": "interception"},
                },
                "required": ["x", "y"],
            },
        ),
        Tool(
            name="move_cursor",
            description="Move the cursor to screen coordinates without clicking.",
            inputSchema={
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "Screen X coordinate"},
                    "y": {"type": "integer", "description": "Screen Y coordinate"},
                },
                "required": ["x", "y"],
            },
        ),
        Tool(
            name="focus_game_window",
            description="Bring the MapleStory game window to the foreground.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="create_template",
            description="Crop a region from the current game frame and save it as a template image in assets/. Templates are saved as grayscale PNGs by default to match existing conventions.",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Template filename relative to assets/ (e.g., 'ui/my_button.png')"},
                    "x": {"type": "integer", "description": "Left edge of crop region (frame coords)"},
                    "y": {"type": "integer", "description": "Top edge of crop region (frame coords)"},
                    "w": {"type": "integer", "description": "Width of crop region"},
                    "h": {"type": "integer", "description": "Height of crop region"},
                    "grayscale": {"type": "boolean", "description": "Save as grayscale (default true)", "default": True},
                },
                "required": ["name", "x", "y", "w", "h"],
            },
        ),
        Tool(
            name="test_template",
            description="Test if a template matches in the current game frame. Returns match positions and count.",
            inputSchema={
                "type": "object",
                "properties": {
                    "template": {"type": "string", "description": "Template filename relative to assets/"},
                    "threshold": {"type": "number", "description": "Match threshold 0.0-1.0 (default 0.8)", "default": 0.8},
                },
                "required": ["template"],
            },
        ),
        Tool(
            name="get_minimap",
            description="Get the current minimap image showing player position and platform layout.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="toggle_bot",
            description="Toggle the bot between enabled and disabled states.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="reload_routine",
            description="Reload the current routine CSV and recalibrate the minimap.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="get_routine",
            description="Get the current routine as structured data showing all points and commands.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="list_templates",
            description="List all template image files in assets/.",
            inputSchema={
                "type": "object",
                "properties": {
                    "subdir": {"type": "string", "description": "Subdirectory to filter (e.g., 'ui/game')"},
                },
            },
        ),
        Tool(
            name="get_movement_state",
            description="Get real-time movement system state: active Move/Adjust operation, target, position, error, velocity, step count, phase, flags, and position history. Use to observe and diagnose movement accuracy in real-time.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="set_config",
            description="Set a bot configuration value at runtime.",
            inputSchema={
                "type": "object",
                "properties": {
                    "debug_adjust": {"type": "boolean", "description": "Enable/disable detailed Adjust movement logging"},
                },
            },
        ),
        # --- Self-update tools ---
        Tool(
            name="read_file",
            description="Read a file from the bot's project directory on the remote machine. Path is relative to the project root.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path relative to project root (e.g., 'src/modules/bot.py')"},
                },
                "required": ["path"],
            },
        ),
        Tool(
            name="write_file",
            description="Write content to a file in the bot's project directory on the remote machine. Use for rapid iteration: push code changes directly without git.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path relative to project root"},
                    "content": {"type": "string", "description": "Complete file content to write"},
                    "create_dirs": {"type": "boolean", "description": "Create parent directories if needed (default true)", "default": True},
                },
                "required": ["path", "content"],
            },
        ),
        Tool(
            name="list_files",
            description="List files and directories in a project subdirectory on the remote bot machine.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path relative to project root (default: root)", "default": "."},
                    "pattern": {"type": "string", "description": "Optional filename filter (e.g., '*.py')"},
                },
            },
        ),
        Tool(
            name="deploy",
            description="Deploy a zip archive of changed files to the bot. Validates .py syntax, backs up overwritten files, extracts in-place. Optionally restarts the bot.",
            inputSchema={
                "type": "object",
                "properties": {
                    "archive": {"type": "string", "description": "Base64-encoded zip archive of files to deploy (paths relative to project root)"},
                    "validate": {"type": "boolean", "description": "Syntax-check .py files before extracting (default true)", "default": True},
                    "restart": {"type": "boolean", "description": "Restart bot after deploy (default false)", "default": False},
                },
                "required": ["archive"],
            },
        ),
        Tool(
            name="get_version",
            description="Get the bot's version from pyproject.toml and last deploy info (timestamp, files updated).",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="restart_bot",
            description="Gracefully restart the bot process. Spawns a new instance and exits. Use after code changes that need a full restart. Bot will be unavailable for ~10 seconds.",
            inputSchema={
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "description": "Reason for restart (logged)", "default": "Code update via Claude Code"},
                },
            },
        ),
        Tool(
            name="run_action",
            description="Run a game controller action on the bot. Available actions: store_meso, store_pets, retrieve_pets, swap_to_first, swap_character, start_dailies, complete_dailies, collect_union_coins, travel_henesys, travel_to_bookmark, ensure_ardent_closed. Actions may take 10-60s.",
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "Action name to execute"},
                },
                "required": ["action"],
            },
        ),
        Tool(
            name="run_command",
            description="Execute a shell command on the remote bot machine. Use for system tasks like launching programs, checking processes, or inspecting the environment.",
            inputSchema={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute"},
                    "timeout": {"type": "integer", "description": "Timeout in seconds (default 30, max 120)", "default": 30},
                    "cwd": {"type": "string", "description": "Working directory (default: project root)"},
                },
                "required": ["command"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict):
    try:
        if name == "capture_screenshot":
            data = await _get_screenshot_b64(
                region=arguments.get("region"),
                quality=arguments.get("quality", 80),
            )
            return [
                ImageContent(
                    type="image",
                    data=data["image"],
                    mimeType="image/jpeg",
                ),
                TextContent(
                    type="text",
                    text=f"Frame size: {data['width']}x{data['height']}",
                ),
            ]

        if name == "get_bot_status":
            data = await _get("/status")
            return [TextContent(type="text", text=json.dumps(data, indent=2))]

        if name == "read_logs":
            data = await _get("/logs", {"lines": str(arguments.get("lines", 50))})
            lines = data.get("lines", [])
            return [TextContent(type="text", text="\n".join(lines) if lines else "(no logs)")]

        if name == "send_key":
            data = await _post("/input/key", {
                "key": arguments["key"],
                "count": arguments.get("count", 1),
                "duration": arguments.get("duration", 0.05),
            })
            return [TextContent(type="text", text=f"Key '{arguments['key']}' sent")]

        if name == "send_click":
            frame_coords = arguments.get("frame_coords", False)
            method = arguments.get("method", "interception")
            data = await _post("/input/click", {
                "x": arguments["x"],
                "y": arguments["y"],
                "button": arguments.get("button", "left"),
                "clicks": arguments.get("clicks", 1),
                "frame_coords": frame_coords,
                "method": method,
            })
            coords_label = "frame" if frame_coords else "screen"
            return [TextContent(type="text", text=f"Clicked ({arguments['x']}, {arguments['y']}) [{coords_label} coords, {method}]")]

        if name == "move_cursor":
            data = await _post("/input/move", {"x": arguments["x"], "y": arguments["y"]})
            return [TextContent(type="text", text=f"Cursor moved to ({arguments['x']}, {arguments['y']})")]

        if name == "focus_game_window":
            data = await _post("/focus")
            return [TextContent(type="text", text="Game window focused")]

        if name == "create_template":
            data = await _post("/template/create", {
                "name": arguments["name"],
                "x": arguments["x"],
                "y": arguments["y"],
                "w": arguments["w"],
                "h": arguments["h"],
                "grayscale": arguments.get("grayscale", True),
            })
            return [TextContent(type="text", text=f"Template saved: {data.get('path')} ({data.get('size', [0,0])[0]}x{data.get('size', [0,0])[1]})")]

        if name == "test_template":
            data = await _post("/template/match", {
                "template": arguments["template"],
                "threshold": arguments.get("threshold", 0.8),
            })
            matches = data.get("matches", [])
            if matches:
                match_strs = [f"  ({m['x']}, {m['y']})" for m in matches]
                return [TextContent(type="text", text=f"Found {len(matches)} match(es):\n" + "\n".join(match_strs))]
            return [TextContent(type="text", text="No matches found")]

        if name == "get_minimap":
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                r = await client.get(
                    f"{BOT_API_URL}/minimap",
                    headers={"Accept": "application/json"},
                )
                r.raise_for_status()
                data = r.json()
            return [
                ImageContent(type="image", data=data["image"], mimeType="image/png"),
            ]

        if name == "toggle_bot":
            data = await _post("/bot/toggle")
            return [TextContent(type="text", text=f"Bot toggled. State: {data.get('state', 'unknown')}")]

        if name == "reload_routine":
            data = await _post("/bot/reload")
            return [TextContent(type="text", text="Routine reloaded")]

        if name == "get_routine":
            data = await _get("/routine")
            return [TextContent(type="text", text=json.dumps(data, indent=2))]

        if name == "list_templates":
            params = {}
            if "subdir" in arguments:
                params["subdir"] = arguments["subdir"]
            data = await _get("/templates", params)
            templates = data.get("templates", [])
            return [TextContent(type="text", text=f"{len(templates)} templates:\n" + "\n".join(templates))]

        if name == "get_movement_state":
            data = await _get("/bot/movement")
            # Compact format: show key fields prominently, history summarized
            active = data.get("active", False)
            if active:
                summary = (
                    f"ACTIVE {data.get('type', '?')} | "
                    f"target=({data['target'][0]:.3f}, {data['target'][1]:.3f}) | "
                    f"pos=({data['position'][0]:.3f}, {data['position'][1]:.3f}) | "
                    f"error={data['error']:.4f} | "
                    f"step {data['step']}/{data['max_steps']} | "
                    f"phase={data.get('phase', '?')} | "
                    f"{data.get('duration_ms', 0)}ms"
                )
            else:
                last = data.get("last_result")
                if last:
                    status = "OK" if last.get("success") else "FAIL"
                    summary = (
                        f"IDLE | Last: {last.get('type', '?')} {status} | "
                        f"error={last.get('error', 0):.4f} | "
                        f"{last.get('duration_ms', 0)}ms | "
                        f"steps={last.get('step', 0)}/{last.get('max_steps', 0)}"
                    )
                else:
                    summary = "IDLE | No recent movement"
            return [TextContent(type="text", text=f"{summary}\n\n{json.dumps(data, indent=2)}")]

        if name == "set_config":
            body = {}
            if "debug_adjust" in arguments:
                body["debug_adjust"] = arguments["debug_adjust"]
            data = await _post("/config", body)
            return [TextContent(type="text", text=f"Config updated: {data.get('updated', {})}")]

        # --- Self-update tools ---

        if name == "read_file":
            data = await _post("/files/read", {"path": arguments["path"]})
            return [TextContent(
                type="text",
                text=f"# {arguments['path']} ({data.get('size', 0)} bytes)\n\n{data.get('content', '')}",
            )]

        if name == "write_file":
            data = await _post("/files/write", {
                "path": arguments["path"],
                "content": arguments["content"],
                "create_dirs": arguments.get("create_dirs", True),
            })
            return [TextContent(type="text", text=f"Written {data.get('size', 0)} bytes to {arguments['path']}")]

        if name == "list_files":
            params = {"path": arguments.get("path", ".")}
            if "pattern" in arguments:
                params["pattern"] = arguments["pattern"]
            data = await _get("/files/list", params)
            entries = data.get("entries", [])
            lines = []
            for e in entries:
                prefix = "d" if e["is_dir"] else "f"
                size_str = f" ({e['size']})" if not e["is_dir"] else ""
                lines.append(f"  [{prefix}] {e['name']}{size_str}")
            return [TextContent(
                type="text",
                text=f"{data.get('path', '.')}/ ({len(entries)} entries)\n" + "\n".join(lines),
            )]

        if name == "deploy":
            body = {
                "archive": arguments["archive"],
                "validate": arguments.get("validate", True),
                "restart": arguments.get("restart", False),
            }
            async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as client:
                try:
                    r = await client.post(f"{BOT_API_URL}/deploy", json=body)
                    r.raise_for_status()
                    data = r.json()
                except (httpx.ReadError, httpx.RemoteProtocolError):
                    return [TextContent(
                        type="text",
                        text="Deploy initiated with restart (connection closed as expected).",
                    )]
            files = data.get("files", [])
            summary = f"Deployed {data.get('file_count', 0)} files"
            if data.get("restarting"):
                summary += " — bot restarting (~10s)"
            summary += f"\nFiles: {', '.join(files[:20])}"
            if len(files) > 20:
                summary += f"\n... and {len(files) - 20} more"
            return [TextContent(type="text", text=summary)]

        if name == "get_version":
            data = await _get("/version")
            return [TextContent(type="text", text=json.dumps(data, indent=2))]

        if name == "restart_bot":
            reason = arguments.get("reason", "Code update via Claude Code")
            async with httpx.AsyncClient(timeout=httpx.Timeout(15.0)) as client:
                try:
                    r = await client.post(f"{BOT_API_URL}/bot/restart", json={"reason": reason})
                    r.raise_for_status()
                    data = r.json()
                    return [TextContent(
                        type="text",
                        text=f"Restart initiated: {data.get('message', '')}. Bot unavailable for ~10s.",
                    )]
                except (httpx.ReadError, httpx.RemoteProtocolError):
                    return [TextContent(
                        type="text",
                        text="Restart initiated (connection closed as expected). Bot unavailable for ~10s.",
                    )]

        if name == "run_action":
            action = arguments["action"]
            # Longer timeout — game actions involve menu navigation and sleeps
            payload = dict(arguments)  # Forward all arguments (action, preset, etc.)
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0)) as client:
                try:
                    r = await client.post(f"{BOT_API_URL}/bot/run-action", json=payload)
                    r.raise_for_status()
                    data = r.json()
                except httpx.ReadTimeout:
                    return [TextContent(type="text", text=f"Action '{action}' timed out (120s). May still be running.")]
            if data.get("ok"):
                return [TextContent(type="text", text=f"Action '{action}' completed. Result: {data.get('result')}")]
            return [TextContent(type="text", text=f"Action '{action}' failed: {data.get('error', 'unknown')}")]

        if name == "run_command":
            body = {"command": arguments["command"]}
            if "timeout" in arguments:
                body["timeout"] = arguments["timeout"]
            if "cwd" in arguments:
                body["cwd"] = arguments["cwd"]
            data = await _post("/system/exec", body)
            output = data.get("stdout", "")
            errors = data.get("stderr", "")
            rc = data.get("returncode", -1)
            text = f"Exit code: {rc}"
            if output:
                text += f"\n\n{output.rstrip()}"
            if errors:
                text += f"\n\nSTDERR:\n{errors.rstrip()}"
            return [TextContent(type="text", text=text)]

        return [TextContent(type="text", text=f"Unknown tool: {name}")]

    except httpx.ConnectError:
        return [TextContent(type="text", text="ERROR: Cannot connect to bot API server. Is the bot running?")]
    except httpx.HTTPStatusError as e:
        return [TextContent(type="text", text=f"ERROR: Bot API returned {e.response.status_code}: {e.response.text}")]
    except Exception as e:
        return [TextContent(type="text", text=f"ERROR: {type(e).__name__}: {e}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Funkytown MCP Server")
    parser.add_argument("--host", help="Bot API host (overrides FUNKYTOWN_HOST env)")
    parser.add_argument("--port", help="Bot API port (overrides FUNKYTOWN_PORT env)")
    args = parser.parse_args()

    # CLI args override env vars
    if args.host or args.port:
        host = args.host or _default_host
        port = args.port or _default_port
        BOT_API_URL = f"http://{host}:{port}"

    print(f"[MCP] Connecting to bot API at {BOT_API_URL}", file=sys.stderr)
    asyncio.run(main())
