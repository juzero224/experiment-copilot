"""Signing in with a ChatGPT account (docs/IMPLEMENTATION_PLAN.md §4.6, D-79).

The user signs in and agrees in their own browser; OpenAI then sends the browser back to
a listener on 127.0.0.1 with a code that this program exchanges for tokens (OAuth 2.0
with PKCE).
"""

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
from dataclasses import asdict
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlencode, urlparse

from experiment_copilot import text
from experiment_copilot.agent import chatgpt_auth
from experiment_copilot.agent.chatgpt_auth import (
    ISSUER,
    PLAN_SCOPE,
    RESOURCE,
    Account,
    LoginError,
    Refused,
    kept_tokens,
    load,
    locked,
    save,
    send,
    shown_code,
)

AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
KEYS_URL = f"{ISSUER}/.well-known/jwks.json"
SCOPE = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
CALLBACK = "/auth/callback"
FIRST_CLIENT_ID = "dynamic_agent_client"  # OpenAI answers with an id of our own to keep
APP_NAME = "Experiment Copilot"
CLOCK_LEEWAY_SECONDS = 5
# DER prefix of a SHA-256 digest in an RSA PKCS #1 v1.5 signature (RFC 8017 §9.2).
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


class SignIn:
    """One sign-in: listens on 127.0.0.1 until OpenAI sends the user's browser back.
    Open `url` in the browser, then wait()."""

    def __init__(self, lang: str) -> None:
        self.lang = lang
        with locked():
            try:
                state = load()
            except LoginError:
                state = {}
            if "host_id" not in state:
                state["host_id"] = uuid.uuid4().urn
                save(state)
        saved = state.get("account")
        self._earlier = Account(**saved) if saved else None
        self._host_id = state["host_id"]
        self._client_id = self._earlier.client_id if self._earlier else None  # once issued
        self._again = False  # whether OpenAI was already asked a second time
        self._outcome: Account | LoginError | None = None
        self._lock = threading.Lock()
        self.answered = threading.Event()
        self._server = _Listener(self)
        self._redirect = f"http://127.0.0.1:{self._server.server_address[1]}{CALLBACK}"
        self.url = self._address()
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def _address(self) -> str:
        """Where the user signs in, with new secrets for this request."""
        self._state = secrets.token_urlsafe(32)
        self._nonce = secrets.token_urlsafe(32)
        self._verifier = secrets.token_urlsafe(64)
        challenge = hashlib.sha256(self._verifier.encode("ascii")).digest()
        request = {
            "client_id": self._client_id or FIRST_CLIENT_ID,
            "ext_agent_host_id": self._host_id,
            "response_type": "code",
            "redirect_uri": self._redirect,
            "scope": SCOPE,
            "resource": RESOURCE,
            "state": self._state,
            "nonce": self._nonce,
            "code_challenge": base64.urlsafe_b64encode(challenge).rstrip(b"=").decode("ascii"),
            "code_challenge_method": "S256",
        }
        if self._client_id is None:
            request["agent_name_hint"] = APP_NAME
        if self._earlier is not None:
            request["login_hint"] = self._earlier.email
        return f"{AUTHORIZE_URL}?{urlencode(request)}"

    def wait(self, seconds: float) -> Account:
        """The account once the user has signed in; LoginError if that failed or took too
        long. Either way the listener is closed."""
        deadline = time.monotonic() + seconds
        try:
            # Short waits: on Windows, Ctrl+C does not interrupt a long one.
            while not self.answered.wait(0.2) and time.monotonic() < deadline:
                pass
        finally:
            self.cancel()
        if isinstance(self._outcome, Account):
            return self._outcome
        raise self._outcome

    def cancel(self) -> None:
        """Stop waiting; an answer that comes later is not used."""
        with self._lock:
            if self._outcome is None:
                self._outcome = LoginError("The sign-in was not completed in the browser in time.")
        self.answered.set()
        self._server.shutdown()
        self._server.server_close()

    def page(self, query: dict[str, str]) -> tuple[HTTPStatus, str]:
        """What the browser shows for the address it was sent back to, or with FOUND the
        address it goes to next. A request without this sign-in's state is not OpenAI's
        answer to it: it is refused and the wait goes on."""
        with self._lock:
            if not hmac.compare_digest(query.get("state", "").encode(), self._state.encode()):
                refusal = text.tr(self.lang, "This is not the sign-in expcopilot is waiting for.")
                return HTTPStatus.BAD_REQUEST, refusal
            if self._outcome is None:
                try:
                    self._outcome = self._finish(query)
                except LoginError as error:
                    self._outcome = error
                if self._outcome is None:
                    self.url = self._address()
                    return HTTPStatus.FOUND, self.url
        if isinstance(self._outcome, LoginError):
            message = text.tr(self.lang, self._outcome.template, **self._outcome.values)
            return HTTPStatus.BAD_REQUEST, message
        return HTTPStatus.OK, text.tr(
            self.lang, "You are signed in. Close this tab and go back to Experiment Copilot."
        )

    def _finish(self, query: dict[str, str]) -> Account | None:
        """The connected account, or None when OpenAI has to be asked once more."""
        if query.get("iss", ISSUER) != ISSUER:
            raise LoginError("The answer did not come from OpenAI. Nothing was saved.")
        if error := query.get("error"):
            if error == "access_denied":
                raise LoginError("The sign-in was declined. Nothing was saved.")
            raise LoginError(
                "OpenAI did not complete the sign-in ({code}).", code=shown_code(error)
            )
        client_id = query.get("client_id")
        if self._client_id is not None:
            if client_id not in (None, self._client_id):
                raise LoginError("OpenAI did not complete the sign-in ({code}).", code="client_id")
            client_id = self._client_id
        elif client_id == FIRST_CLIENT_ID:  # no id of our own yet: not registered
            raise LoginError("OpenAI did not complete the sign-in ({code}).", code="client_id")
        if not client_id or not query.get("code"):
            raise LoginError("OpenAI did not complete the sign-in ({code}).", code="no code")
        form = {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": query["code"],
            "code_verifier": self._verifier,
            "redirect_uri": self._redirect,
            "resource": RESOURCE,
        }
        try:
            try:
                answer = send(chatgpt_auth.TOKEN_URL, form)
            except Refused as error:
                if error.code != "invalid_grant" or self._again:
                    raise
                # OpenAI's documented way on: drop the code, keep the id it issued and
                # start a new authorization with it.
                self._client_id, self._again = client_id, True
                return None
            tokens = kept_tokens(answer)
            claims = verified_claims(
                str(answer.get("id_token")), send(KEYS_URL), client_id, self._nonce
            )
        except Refused as error:
            raise LoginError(
                "OpenAI did not complete the sign-in ({code}).", code=error.code
            ) from None
        if self._earlier is not None and claims["sub"] != self._earlier.subject:
            raise LoginError(
                "This is a different ChatGPT account from the connected one. Disconnect that "
                "one first (`expcopilot logout`), then sign in."
            )
        found = Account(client_id, claims["sub"], str(claims.get("email") or ""))
        with locked():
            save(load() | {"account": asdict(found), "tokens": tokens})
        return found


class _Listener(ThreadingHTTPServer):
    """Receives the browser when OpenAI sends it back: 127.0.0.1 only, one path."""

    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, sign_in: SignIn) -> None:
        super().__init__(("127.0.0.1", 0), _Callback)
        self.sign_in = sign_in


class _Callback(BaseHTTPRequestHandler):
    server: _Listener
    timeout = 30  # a browser may open a connection and send nothing

    def log_message(self, format, *args) -> None:  # the address holds the code
        pass

    def do_GET(self) -> None:
        url = urlparse(self.path)
        host = f"127.0.0.1:{self.server.server_address[1]}"
        if url.path != CALLBACK or self.headers.get("Host") != host:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        sign_in = self.server.sign_in
        status, message = sign_in.page(dict(parse_qsl(url.query)))
        if status == HTTPStatus.FOUND:
            self.send_response(status)
            self.send_header("Location", message)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            return
        body = (
            f'<!doctype html><html lang="{sign_in.lang}"><meta charset="utf-8">'
            f"<title>{APP_NAME}</title><p>{escape(message)}</p></html>"
        ).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)
        finally:
            if sign_in._outcome is not None:
                sign_in.answered.set()  # only now: the program may end right after


def verified_claims(
    token: str, keys: dict, client_id: str, nonce: str, now: float | None = None
) -> dict:
    """The claims of an ID token OpenAI signed for this program and this sign-in: RS256
    signature, issuer, audience, end time, nonce and a subject. LoginError otherwise."""
    try:
        header_part, claims_part, signature_part = token.split(".")
        header = json.loads(_decoded(header_part))
        claims = json.loads(_decoded(claims_part))
        signature = _decoded(signature_part)
        kid = header.get("kid")
        key = next(
            k
            for k in keys["keys"]
            if kid and k.get("kid") == kid and k["kty"] == "RSA" and k.get("use", "sig") == "sig"
        )
        modulus = int.from_bytes(_decoded(key["n"]))
        exponent = int.from_bytes(_decoded(key["e"]))
        audience = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
        valid = (
            header.get("alg") == "RS256"
            and _signed(f"{header_part}.{claims_part}".encode(), signature, modulus, exponent)
            and claims["iss"] == ISSUER
            and audience == [client_id]
            and claims["exp"] + CLOCK_LEEWAY_SECONDS > (time.time() if now is None else now)
            and hmac.compare_digest(str(claims["nonce"]).encode(), nonce.encode())
            and isinstance(claims["sub"], str)
            and claims["sub"] != ""
        )
    except (ValueError, KeyError, TypeError, AttributeError, StopIteration, binascii.Error):
        valid = False
    if not valid:
        raise LoginError("The sign-in could not be checked as OpenAI's. Nothing was saved.")
    return claims


def _signed(message: bytes, signature: bytes, modulus: int, exponent: int) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256: rebuild the whole padded block and compare, so
    nothing in the signature is parsed (RFC 8017 §8.2.2)."""
    size = (modulus.bit_length() + 7) // 8
    number = int.from_bytes(signature)
    if size < 256 or len(signature) != size or number >= modulus:
        return False
    digest = SHA256_PREFIX + hashlib.sha256(message).digest()
    expected = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    return hmac.compare_digest(pow(number, exponent, modulus).to_bytes(size), expected)


def _decoded(part: str) -> bytes:
    return base64.b64decode(part + "=" * (-len(part) % 4), altchars=b"-_", validate=True)
