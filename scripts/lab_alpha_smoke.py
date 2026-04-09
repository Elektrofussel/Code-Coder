#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any


def _get_json(base_url: str, path: str, timeout: int = 20) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(f"{base_url}{path}")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8", "replace"))
        return resp.status, body


def _post_json(base_url: str, path: str, payload: dict[str, Any] | None = None, timeout: int = 30) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8", "replace"))
        return resp.status, body


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _smoke_core(base_url: str) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    paths = [
        "/api/health",
        "/api/dashboard",
        "/api/projects",
        "/api/workspace",
        "/api/git/status",
        "/api/orchestrator/status",
        "/api/agents",
        "/api/roles",
        "/api/updates/check",
        "/api/control-center/status",
        "/api/version",
        "/api/changelog",
    ]
    for path in paths:
        status, body = _get_json(base_url, path)
        _expect(status == 200, f"{path} returned {status}")
        summary[path] = body
    return summary


def _exercise_boss_chat(base_url: str, project_id: str) -> dict[str, Any]:
    _, before = _get_json(base_url, f"/api/boss-chat/status?project={project_id}")
    before_data = before.get("data", {})

    status, payload = _post_json(
        base_url,
        f"/api/boss-chat/message?project={project_id}",
        {"message": "Antworte nur mit READY."},
        timeout=210,
    )
    _expect(status == 200, f"boss chat message returned {status}")

    message = ((payload.get("data") or {}).get("message") or {}).get("content", "")
    _expect(bool(message.strip()), "boss chat returned an empty message")

    _, after = _get_json(base_url, f"/api/boss-chat/status?project={project_id}")
    after_data = after.get("data", {})
    _expect(after_data.get("isGenerating") is False, "boss chat stayed in generating state")
    _expect(
        int(after_data.get("messageCount") or 0) >= int(before_data.get("messageCount") or 0) + 2,
        "boss chat history did not grow by user+assistant messages",
    )

    return {
        "boss_agent": after_data.get("bossAgent"),
        "duration_ms": (payload.get("data") or {}).get("durationMs"),
        "message_preview": message[:120],
    }


def _exercise_orchestrator(base_url: str, project_id: str) -> dict[str, Any]:
    status, started = _post_json(base_url, f"/api/orchestrator/run?project={project_id}", {"args": []})
    _expect(status == 201, f"orchestrator run returned {status}")
    last = started
    for _ in range(8):
        time.sleep(2)
        _, polled = _get_json(base_url, f"/api/orchestrator/status?project={project_id}")
        last = polled
        current = polled.get("data", {})
        state = str(current.get("status") or "")
        if state not in {"running", "starting", "paused"}:
            return {"start": started, "final": polled, "stopped": None}
    stop_status, stopped = _post_json(base_url, f"/api/orchestrator/stop?project={project_id}", {})
    _expect(stop_status == 200, f"orchestrator stop returned {stop_status}")

    post_stop = stopped
    for _ in range(8):
        time.sleep(2)
        _, polled = _get_json(base_url, f"/api/orchestrator/status?project={project_id}")
        post_stop = polled
        current = polled.get("data", {})
        state = str(current.get("status") or "")
        if state not in {"running", "starting", "paused"}:
            break

    final_state = str(post_stop.get("data", {}).get("status") or "")
    _expect(final_state not in {"running", "starting", "paused"}, f"orchestrator did not settle after stop, last status={final_state}")
    return {"start": started, "final": last, "stopped": stopped, "post_stop": post_stop}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run alpha smoke checks against a live WebUI host.")
    parser.add_argument("--base-url", required=True, help="Base URL, e.g. http://127.0.0.1:8080")
    parser.add_argument("--expect-initialized", choices=["true", "false"], default=None)
    parser.add_argument("--expect-mode", default=None, help="Expected control center system_mode")
    parser.add_argument("--exercise-boss-chat", action="store_true")
    parser.add_argument("--exercise-orchestrator", action="store_true")
    args = parser.parse_args()

    try:
        summary = _smoke_core(args.base_url.rstrip("/"))
        cc = summary["/api/control-center/status"]["data"]
        if args.expect_initialized is not None:
            expected = args.expect_initialized == "true"
            _expect(bool(cc.get("initialized")) is expected, f"expected initialized={expected}, got {cc.get('initialized')}")
        if args.expect_mode:
            _expect(str(cc.get("system_mode")) == args.expect_mode, f"expected system_mode={args.expect_mode}, got {cc.get('system_mode')}")

        active_project = summary["/api/projects"]["data"].get("activeProjectId")
        project_id = str(active_project or "")
        if not project_id:
            _, active = _get_json(args.base_url.rstrip("/"), "/api/projects/active")
            project_id = str(active.get("data", {}).get("id") or "")

        result: dict[str, Any] = {
            "core": {
                "control_center": {
                    "initialized": cc.get("initialized"),
                    "system_mode": cc.get("system_mode"),
                    "providers": cc.get("providers"),
                    "subscriptions": cc.get("subscriptions"),
                    "agents": cc.get("agents"),
                },
                "active_project_id": project_id,
            }
        }

        if args.exercise_boss_chat:
            _expect(bool(project_id), "boss chat smoke requires an active project")
            result["boss_chat"] = _exercise_boss_chat(args.base_url.rstrip("/"), project_id)

        if args.exercise_orchestrator:
            _expect(bool(project_id), "orchestrator smoke requires an active project")
            result["orchestrator"] = _exercise_orchestrator(args.base_url.rstrip("/"), project_id)

        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    except urllib.error.HTTPError as exc:
        print(f"HTTP error: {exc.code} {exc.reason}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"alpha smoke failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
