"""The connected ChatGPT account and its tokens (docs/IMPLEMENTATION_PLAN.md §4.6, D-79).

OpenAI lets an open-source program running on its user's own computer use that user's
ChatGPT plan. chatgpt_login.SignIn connects an account; this module keeps its tokens in
one file in the home folder, renews them and ends the session. Tokens go to OpenAI and to
that file, never into output, logs or error messages.
"""

import json
import os
import re
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, TypeVar

import httpx2

from experiment_copilot import __version__, config

FOLDER = Path.home() / ".expcopilot"
ISSUER = "https://auth.openai.com"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
REVOKE_URL = f"{ISSUER}/api/accounts/oauth/revoke"
RESOURCE = "https://api.openai.com/v1"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
# Refusals after which the saved refresh token can never work again.
ENDED = {
    "invalid_grant",
    "invalid_refresh_token",
    "token_expired",
    "refresh_token_expired",
    "refresh_token_invalidated",
    "refresh_token_reused",
}

Kept = TypeVar("Kept")


class LoginError(Exception):
    """The ChatGPT sign-in could not be made or used. As with LLMError, the template and
    its values let the caller show the message in another language (D-41)."""

    def __init__(self, template: str, **values: object) -> None:
        super().__init__(template.format(**values) if values else template)
        self.template = template
        self.values = values


class Refused(Exception):
    """OpenAI answered a request with an error status; code is its error code."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(f"{status} {code}")
        self.code = code or f"HTTP {status}"


@dataclass(frozen=True)
class Account:
    client_id: str  # what OpenAI registered this computer's program as
    subject: str
    email: str


def account() -> Account | None:
    """The connected ChatGPT account, or None. It stays connected when its session has
    ended, so the caller asks to sign in again instead of quietly using an API key."""
    saved = load().get("account")
    return Account(**saved) if saved else None


def session_ended() -> bool:
    """An account is connected, but its session is over: it has to sign in again."""
    state = load()
    return bool(state.get("account")) and not state.get("tokens")


def access_token() -> str:
    """A token for one request, refreshed when it is about to end."""
    if token := _usable(load()):
        return token
    with locked():
        state = load()  # another expcopilot may have refreshed it while this one waited
        if token := _usable(state):
            return token
        return _refresh(state)


def sign_out() -> bool | None:
    """Ask OpenAI to end the session and forget the account. Whether OpenAI confirmed it;
    None when no account was connected."""
    with locked():
        try:
            state = load()
        except LoginError:
            save({})
            return False
        if not state.get("account"):
            return None
        confirmed = True
        if tokens := state.get("tokens"):
            form = {
                "token": tokens["refresh_token"],
                "token_type_hint": "refresh_token",
                "client_id": state["account"]["client_id"],
            }
            try:
                send(REVOKE_URL, form)
            except (LoginError, Refused):
                confirmed = False
        save({"host_id": state["host_id"]})
        return confirmed


def _usable(state: dict) -> str | None:
    """The saved access token while it lasts long enough. LoginError when no session is
    left to refresh."""
    if not state.get("account"):
        raise LoginError("No ChatGPT account is connected. Sign in with `expcopilot login`.")
    tokens = state.get("tokens")
    if not tokens:
        raise _ended_error()
    left = tokens["expires_at"] - time.time()
    return tokens["access_token"] if left > config.TOKEN_REFRESH_SECONDS else None


def _ended_error() -> LoginError:
    return LoginError(
        "The ChatGPT sign-in has ended. Sign in again (`expcopilot login`, or the button on "
        "the local screen), or disconnect it (`expcopilot logout`) to use OPENAI_API_KEY."
    )


def _refresh(state: dict) -> str:
    """New tokens for old, saved together: a refresh token works once."""
    tokens = state["tokens"]
    form = {
        "grant_type": "refresh_token",
        "client_id": state["account"]["client_id"],
        "refresh_token": tokens["refresh_token"],
        "resource": RESOURCE,
    }
    try:
        kept = {"scope": tokens["scope"], "refresh_token": tokens["refresh_token"]}
        renewed = kept_tokens(kept | send(TOKEN_URL, form))
    except Refused as error:
        if error.code in ENDED:
            del state["tokens"]
            save(state)
            raise _ended_error() from None
        if tokens["expires_at"] > time.time():
            return tokens["access_token"]
        raise LoginError(
            "OpenAI did not renew the ChatGPT sign-in ({code}). Try again in a moment; if it "
            "keeps failing, disconnect (`expcopilot logout`) and sign in again.",
            code=error.code,
        ) from None
    except LoginError:
        if tokens["expires_at"] > time.time():  # a short network problem
            return tokens["access_token"]
        raise
    state["tokens"] = renewed
    save(state)
    return renewed["access_token"]


def kept_tokens(answer: dict) -> dict:
    """What is kept of a token answer. Without the plan scope no request would work."""
    scope = str(answer.get("scope") or "")
    if PLAN_SCOPE not in scope.split():
        raise LoginError(
            "This sign-in does not allow using your ChatGPT plan, so nothing was saved. Sign in "
            "again and allow it; the plan or its workspace may also not offer it."
        )
    try:
        return {
            "access_token": str(answer["access_token"]),
            "refresh_token": str(answer["refresh_token"]),
            "expires_at": time.time() + float(answer["expires_in"]),
            "scope": scope,
        }
    except (KeyError, TypeError, ValueError):
        raise LoginError("OpenAI did not complete the sign-in ({code}).", code="tokens") from None


def send(url: str, form: dict | None = None) -> dict:
    """The JSON answer to a GET, or to a POST of a form. With httpx2, which openai installs
    and which leaves checking certificates to the system: urllib does it itself with what
    the Windows store holds, and there an expired one made OpenAI's sign-in server look
    untrusted (seen 2026-12-25)."""
    try:
        response = httpx2.request(
            "GET" if form is None else "POST",
            url,
            data=form,
            headers={"User-Agent": f"expcopilot/{__version__}", "Accept": "application/json"},
            timeout=config.LLM_TIMEOUT_SECONDS,
        )
    except httpx2.HTTPError:
        raise LoginError(
            "Could not reach OpenAI for the ChatGPT sign-in. Check your network and try again."
        ) from None
    try:
        answer = response.json() if response.content else {}
    except ValueError:
        answer = None
    if not response.is_success:
        raise Refused(response.status_code, _error_code(answer))
    if not isinstance(answer, dict):
        raise Refused(response.status_code, "not JSON")
    return answer


def _error_code(answer: object) -> str:
    """`error` is a string in OAuth answers and an object with a code in OpenAI's others."""
    found = answer.get("error") if isinstance(answer, dict) else None
    if isinstance(found, dict):
        found = found.get("code")
    return shown_code(found) if found else ""


def shown_code(value: object) -> str:
    """An error code fit to show; anything longer or stranger is not repeated."""
    return str(value) if re.fullmatch(r"[\w.-]{1,60}", str(value)) else "unknown error"


# --- The file ------------------------------------------------------------------------------


def _path() -> Path:
    return FOLDER / "chatgpt.json"


def load() -> dict:
    """What is saved, or {} before the first sign-in."""
    try:
        state = json.loads(_retried(lambda: _path().read_text(encoding="utf-8")))
        if not isinstance(state, dict):
            raise ValueError("not an object")
        return state
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise LoginError(
            "The ChatGPT sign-in saved in {path} cannot be read. Run `expcopilot logout`, then "
            "sign in again.",
            path=_path(),
        ) from None


def save(state: dict) -> None:
    """Replace the file in one step, readable by its owner only (on Windows the home folder
    is already the user's own)."""
    temporary = FOLDER / f".chatgpt-{uuid.uuid4().hex}.tmp"
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with open(descriptor, "w", encoding="utf-8") as file:
            json.dump(state, file, indent=2)
        _retried(lambda: os.replace(temporary, _path()))
    except OSError as error:
        temporary.unlink(missing_ok=True)
        raise LoginError(
            "Could not save the ChatGPT sign-in to {path}: {reason}",
            path=_path(),
            reason=error.strerror or type(error).__name__,
        ) from None


def _retried(action: Callable[[], Kept]) -> Kept:
    """On Windows a file cannot be replaced or opened in the instant another thread or
    program has it open."""
    for _ in range(40):
        try:
            return action()
        except PermissionError:
            time.sleep(0.05)
    return action()


@contextmanager
def locked() -> Iterator[None]:
    """One change at a time, across threads and programs. The system frees the lock if a
    program ends while holding it."""
    try:
        FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
        file = (FOLDER / "chatgpt.lock").open("ab")
    except OSError as error:
        raise LoginError(
            "Could not save the ChatGPT sign-in to {path}: {reason}",
            path=_path(),
            reason=error.strerror or type(error).__name__,
        ) from None
    with file:
        deadline = time.monotonic() + 2 * config.LLM_TIMEOUT_SECONDS
        while not _lock(file, take=True):
            if time.monotonic() > deadline:
                raise LoginError(
                    "Another expcopilot is using the ChatGPT sign-in. Try again in a moment."
                )
            time.sleep(0.05)
        try:
            yield
        finally:
            _lock(file, take=False)


def _lock(file: BinaryIO, *, take: bool) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK if take else msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB if take else fcntl.LOCK_UN)
    except OSError:
        return False
    return True
