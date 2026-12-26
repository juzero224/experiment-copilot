"""A stand-in for OpenAI's sign-in and model servers on 127.0.0.1 (D-79, §9.1).

It checks what the real ones are documented to check: the PKCE verifier, the redirect
address, and that a refresh token works once. The RSA key was made for these tests with
openssl and is used nowhere else.
"""

import base64
import contextlib
import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlencode, urlparse

import httpx2

from experiment_copilot.agent import chatgpt_auth, chatgpt_login, client

N = (
    "b0e098845d214b115adc58e6095e1064fc9f9f60e6a68ac18bb035ce321f2855f278a5bb856ca826495b76de"
    "f0d16f5e43df43d5f8d87152cefcf64163f12786eab54b548fc01a1374a40ce00b5a8a4188d83101de2984e8"
    "a3a5559b8f7fe3df8519ab706adc4036af12df0c8be3bb05016fa7d7124cde1bbe5cd5541b9743da8b6c2889"
    "23b1f3edde7d9cbc6101fc47c6775a4d61895580e990c09df0f798d235a184952d40e799fb7e63b5d7b92846"
    "e5716e055378874b82298f333628da58524e7d15c310752453fc50e111453389fc1ad0ab86923f8dbb608515"
    "9444ee418d58cd91a7311eab52697a0171245374d79b8f3af57bfe25517a112876865c91"
)
D = (
    "895ce315687e029e67c1d8084e1e0efd5e735883189d1e0551467782baca17b927a52a9086fdeb58508007c0"
    "fba4aaa8ba6d197182e014a20abdc940df2cd9559dd14dbf4e24121c29e97d56417aff0406125f7ce3dbbaac"
    "30eaa5a139c04867be26414dfcaf2fef47e78ff15e726d3b65f22096964fbbee2fd84894191950478e3ff556"
    "beacd825ff3b123f7df706ca71ceddc18a2714595a33fca35269e8949b64af9d0601e871301d852b4f5b20b6"
    "96741693a4040cb381221ed3f7324b8b27313e1d0ac3d6596cb53b9ec72dca1b444ab291b7088a828799cc40"
    "581e973d44b57f407556bbd832fe3bb38cd0d3d053c24492a5103ebd0a8349d273dd025"
)
# `openssl dgst -sha256 -sign` with that key over b"header.claims".
OPENSSL_SIGNATURE = (
    "a066245361c6afdcd035b558bb99e7609b9b7ca62853c853e745c99219a3e955ff017a015fe845f2a14c54f5"
    "e08c925b70d7ddf74e2e9d33b014adb2a23431b40eecceab2e96ea90b96648ccca6d2263316e03774d4cbccd"
    "51bf600dc3bc824ca56b3d352907b72ceee2d050d3eeb3ed42f3d74f794e750f8d8cb2a5ef9810c77094f02d"
    "63042f91ef8ea834a8ac7ebc8c146138717715a253b4e903ea4120cf685f3917a562f700d2e4ad57a2eb85bb"
    "c1fb7fe25a8594c458de60b1434af3d94228e6a038d13f841024779d03b6c35f821e0886d1d79e5c61bfff73"
    "54c190c81baf818027cdea6a3cb87aeffefbc0ae2e1377cb0d4be810d9bd3848530de6b8"
)

EXPONENT = 65537
MODULUS = int(N, 16)
SIZE = 256


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def signed(claims: dict, header: dict | None = None) -> str:
    """A JWT signed with the test key."""
    header = header or {"alg": "RS256", "kid": "test-key"}
    message = ".".join(b64(json.dumps(part).encode()) for part in (header, claims))
    digest = chatgpt_login.SHA256_PREFIX + hashlib.sha256(message.encode()).digest()
    block = b"\x00\x01" + b"\xff" * (SIZE - len(digest) - 3) + b"\x00" + digest
    signature = pow(int.from_bytes(block), int(D, 16), MODULUS).to_bytes(SIZE)
    return f"{message}.{b64(signature)}"


KEYS = {
    "keys": [
        {
            "kty": "RSA",
            "kid": "test-key",
            "use": "sig",
            "alg": "RS256",
            "n": b64(MODULUS.to_bytes(SIZE)),
            "e": b64(EXPONENT.to_bytes(3)),
        }
    ]
}


class FakeOpenAI(ThreadingHTTPServer):
    """What it answers can be changed: `email`, `subject`, `scope`, `refusals` (path ending
    -> (status, body)), `models`, `streams` (a list of event lists, one per request)."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        self.email, self.subject = "user@example.com", "user-1"
        self.scope = chatgpt_login.SCOPE
        self.expires_in = 3600
        self.claims: dict = {}  # replaces claims of the ID token
        self.refusals: dict[str, tuple[int, object]] = {}
        self.models = [{"slug": "gpt-6-luna", "display_name": "Luna", "visibility": "list"}]
        self.streams: list[list[dict] | None] = []  # None: signs of life, but no answer
        self.requests: list[dict] = []  # path, headers and form or JSON body of each
        self.stale_codes = 0  # how many codes are refused although they are right
        self.current = 0  # the refresh token that still works
        self.asked: dict = {}  # the last sign-in address the browser opened

    def start(self, monkeypatch) -> "FakeOpenAI":
        monkeypatch.setattr(chatgpt_login, "AUTHORIZE_URL", f"{self.url}/authorize")
        monkeypatch.setattr(chatgpt_login, "KEYS_URL", f"{self.url}/keys")
        monkeypatch.setattr(chatgpt_auth, "TOKEN_URL", f"{self.url}/token")
        monkeypatch.setattr(chatgpt_auth, "REVOKE_URL", f"{self.url}/revoke")
        monkeypatch.setattr(client, "PLAN_URL", f"{self.url}/v1")
        threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def sent(self, ending: str) -> list[dict]:
        return [r for r in self.requests if r["path"].endswith(ending)]

    def browser(self, address: str, **changes) -> httpx2.Response:
        """The user signs in at `address`; OpenAI sends their browser back. `changes`
        replace what the callback carries (None leaves it out)."""
        self.asked = dict(parse_qsl(urlparse(address).query))
        first = self.asked["client_id"] == chatgpt_login.FIRST_CLIENT_ID
        back = {
            "code": "code-1",
            "state": self.asked["state"],
            "client_id": "oaiapp_test" if first else self.asked["client_id"],
            "scope": self.scope,
            "iss": chatgpt_auth.ISSUER,
        } | changes
        query = urlencode({k: v for k, v in back.items() if v is not None})
        return httpx2.get(f"{self.asked['redirect_uri']}?{query}")

    # --- Answers ---------------------------------------------------------------------------

    def token(self, form: dict) -> tuple[int, dict]:
        if form["grant_type"] == "refresh_token":
            if form["refresh_token"] != f"refresh-{self.current}":
                return 400, {"error": "refresh_token_reused"}
        else:
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            if b64(digest) != self.asked["code_challenge"] or form["code"] != "code-1":
                return 400, {"error": "invalid_grant"}
            if self.stale_codes:
                self.stale_codes -= 1
                return 400, {"error": "invalid_grant"}
            if form["redirect_uri"] != self.asked["redirect_uri"]:
                return 400, {"error": "invalid_request"}
        self.current += 1
        claims = {
            "iss": chatgpt_auth.ISSUER,
            "aud": form["client_id"],
            "sub": self.subject,
            "email": self.email,
            "exp": time.time() + 600,
            "nonce": self.asked.get("nonce"),
        } | self.claims
        return 200, {
            "access_token": f"access-{self.current}",
            "refresh_token": f"refresh-{self.current}",
            "id_token": signed(claims),
            "token_type": "Bearer",
            "expires_in": self.expires_in,
            "scope": self.scope,
        }


class _Handler(BaseHTTPRequestHandler):
    server: FakeOpenAI

    def log_message(self, format, *args) -> None:
        pass

    def do_GET(self) -> None:
        self._answer(None)

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
        is_json = self.headers["Content-Type"].startswith("application/json")
        self._answer(json.loads(raw) if is_json else dict(parse_qsl(raw)))

    def _answer(self, body: dict | None) -> None:
        fake = self.server
        name = re.sub(r"\?.*", "", self.path).rsplit("/", 1)[1]
        sent = {header.lower(): value for header, value in self.headers.items()}
        fake.requests.append({"path": self.path, "headers": sent, "body": body})
        if name in fake.refusals:
            self._json(*fake.refusals[name])
        elif name == "token":
            self._json(*fake.token(body))
        elif name == "keys":
            self._json(200, KEYS)
        elif name == "models":
            self._json(200, {"models": fake.models})
        elif name == "responses":
            self._stream(fake.streams.pop(0))
        else:
            self._send(200, b"", "text/plain")  # revoke answers with an empty 200

    def _stream(self, events: list[dict] | None) -> None:
        if events is None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            with contextlib.suppress(OSError):  # until the program closes the connection
                while True:
                    self.wfile.write(b": still here\n\n")
                    time.sleep(0.02)
            return
        lines = [
            f"event: {e['type']}\ndata: {json.dumps(e | {'sequence_number': n})}\n\n"
            for n, e in enumerate(events)
        ]
        self._send(200, "".join(lines).encode(), "text/event-stream")

    def _json(self, status: int, body: object) -> None:
        self._send(status, json.dumps(body).encode(), "application/json")

    def _send(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


# --- Streamed answers -----------------------------------------------------------------------


def streamed(reply: client.Reply) -> list[dict]:
    """The events of a whole answer that says and calls what `reply` does."""
    items = []
    if reply.text:
        content = [{"type": "output_text", "text": reply.text, "annotations": []}]
        items.append({"type": "message", "id": "m", "role": "assistant", "content": content})
    items += [
        {
            "type": "function_call",
            "id": f"fc_{call.id}",
            "call_id": call.id,
            "namespace": client.NAMESPACE,
            "name": call.name,
            "arguments": call.arguments,
        }
        for call in reply.tool_calls
    ]
    done = [
        {"type": "response.output_item.done", "output_index": n, "item": item}
        for n, item in enumerate(items)
    ]
    finished = {"id": "r", "status": "completed", "output": []}  # as with store: false
    return [
        {"type": "response.created", "response": {"id": "r", "status": "in_progress"}},
        *done,
        {"type": "response.completed", "response": finished},
    ]
