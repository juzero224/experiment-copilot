"""MCP messages over standard input and output (docs/IMPLEMENTATION_PLAN.md §4.7, D-80).

Claude Code or Codex starts `expcopilot mcp` as its own process and writes one JSON-RPC
message per line in UTF-8; the answers go back the same way. This module only carries
messages: what the tools do is in cli_mcp.py. Calls are worked through one at a time, also
while a tool waits for the user's answer to `Server.ask`.
"""

import json
import sys
import traceback
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import BinaryIO

# 2025-03-26 is left out: only that version requires taking several messages in one line.
VERSIONS = ("2025-11-25", "2025-06-18", "2024-11-05")
NOT_JSON, NOT_A_MESSAGE, NO_METHOD, BAD_PARAMS = -32700, -32600, -32601, -32602


class ToolError(Exception):
    """What a tool could not do, and why; the assistant reads it and can try again."""


class _Refused(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class _Cancelled(Exception):
    """The client gave up the call that is running."""


@dataclass(frozen=True)
class Tool:
    description: str
    parameters: dict  # JSON Schema of the arguments
    run: Callable[[dict], dict]  # arguments to result; raises ToolError
    read_only: bool = False


class Server:
    """Answers one client until its input ends."""

    def __init__(self, version: str, instructions: str, read: BinaryIO, write: BinaryIO) -> None:
        self.version = version
        self.instructions = instructions
        self.tools: dict[str, Tool] = {}
        self._read, self._write = read, write
        self._can_ask = False  # the client shows forms from a server (elicitation)
        self._later: deque[dict] = deque()  # came while a tool waited for the user
        self._running: object = None  # id of the request being answered
        self._asked = 0

    def run(self) -> None:
        try:
            while True:
                self._handle(self._later.popleft() if self._later else self._next())
        except EOFError:
            return

    def ask(self, message: str, schema: dict) -> dict | None:
        """The user's answer to a form the client shows, or None when it showed none or the
        user closed or declined it."""
        if not self._can_ask:
            return None
        self._asked += 1
        asked = f"ask-{self._asked}"
        params = {"message": message, "requestedSchema": schema}
        self._send({"id": asked, "method": "elicitation/create", "params": params})
        while True:
            answer = self._next()
            method = answer.get("method")
            if method is None and answer.get("id") == asked:
                result = answer.get("result")
                if not isinstance(result, dict) or result.get("action") != "accept":
                    return None
                content = result.get("content")
                return content if isinstance(content, dict) else None
            if method == "notifications/cancelled":
                if _params(answer).get("requestId") == self._running:
                    raise _Cancelled
            elif method == "ping":
                self._send({"id": answer.get("id"), "result": {}})
            elif method is not None and "id" in answer:
                self._later.append(answer)

    def _next(self) -> dict:
        while line := self._read.readline():
            if not line.strip():
                continue
            try:
                message = json.loads(line.decode("utf-8"))
            except ValueError:
                self._send(_error(None, NOT_JSON, "Not a JSON message in UTF-8."))
                continue
            if isinstance(message, dict):
                return message
            self._send(_error(None, NOT_A_MESSAGE, "Send one message per line."))
        raise EOFError

    def _handle(self, message: dict) -> None:
        if "method" not in message or "id" not in message:
            return  # a notification, or an answer nobody waits for any more
        self._running = message["id"]
        try:
            result = self._answer(str(message["method"]), _params(message))
        except _Refused as refusal:
            self._send(_error(message["id"], refusal.code, str(refusal)))
        except _Cancelled:
            pass  # the client no longer wants an answer
        else:
            self._send({"id": message["id"], "result": result})

    def _answer(self, method: str, params: dict) -> dict:
        if method == "initialize":
            return self._initialized(params)
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [_listed(name, tool) for name, tool in self.tools.items()]}
        if method == "tools/call":
            return self._called(params)
        raise _Refused(NO_METHOD, f"No method named {method}.")

    def _initialized(self, params: dict) -> dict:
        capabilities = params.get("capabilities")
        forms = capabilities.get("elicitation") if isinstance(capabilities, dict) else None
        # {} means forms; a client that only opens web pages says {"url": {}}.
        self._can_ask = isinstance(forms, dict) and ("form" in forms or "url" not in forms)
        wanted = params.get("protocolVersion")
        return {
            "protocolVersion": wanted if wanted in VERSIONS else VERSIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "experiment-copilot", "version": self.version},
            "instructions": self.instructions,
        }

    def _called(self, params: dict) -> dict:
        name, arguments = params.get("name"), params.get("arguments") or {}
        tool = self.tools.get(name) if isinstance(name, str) else None
        if tool is None:
            raise _Refused(BAD_PARAMS, f"No tool named {name}.")
        if not isinstance(arguments, dict):
            raise _Refused(BAD_PARAMS, "arguments is not an object.")
        try:
            return _content(json.dumps(tool.run(arguments), ensure_ascii=False))
        except ToolError as error:
            return _content(str(error), failed=True)
        except (EOFError, _Cancelled):
            raise
        except Exception as error:  # one failed call must not end the user's other tools
            traceback.print_exc(file=sys.stderr)
            return _content(f"The tool failed: {error!r}", failed=True)

    def _send(self, message: dict) -> None:
        line = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False)
        self._write.write(line.encode("utf-8", "replace") + b"\n")
        self._write.flush()


def _params(message: dict) -> dict:
    params = message.get("params")
    return params if isinstance(params, dict) else {}


def _error(message_id: object, code: int, reason: str) -> dict:
    return {"id": message_id, "error": {"code": code, "message": reason}}


def _content(written: str, failed: bool = False) -> dict:
    return {"content": [{"type": "text", "text": written}], "isError": failed}


def _listed(name: str, tool: Tool) -> dict:
    return {
        "name": name,
        "description": tool.description,
        "inputSchema": tool.parameters,
        "annotations": {"readOnlyHint": tool.read_only, "openWorldHint": False},
    }
