"""Signing in with a ChatGPT account (docs/IMPLEMENTATION_PLAN.md §4.6, D-79), against a
stand-in for OpenAI's sign-in server on 127.0.0.1."""

import json
import os
import threading
import time

import httpx2
import pytest
from fake_openai import (
    EXPONENT,
    KEYS,
    MODULUS,
    OPENSSL_SIGNATURE,
    b64,
    signed,
)

from experiment_copilot import config
from experiment_copilot.agent import chatgpt_auth, chatgpt_login
from experiment_copilot.agent.chatgpt_auth import Account, LoginError
from experiment_copilot.agent.chatgpt_login import SignIn

MINE = Account("oaiapp_test", "user-1", "user@example.com")


def saved() -> dict:
    return json.loads((chatgpt_auth.FOLDER / "chatgpt.json").read_text(encoding="utf-8"))


def change_saved(**tokens) -> None:
    state = saved()
    state["tokens"] |= tokens
    (chatgpt_auth.FOLDER / "chatgpt.json").write_text(json.dumps(state), encoding="utf-8")


def sign_in(server, **changes) -> Account:
    attempt = SignIn("en")
    server.browser(attempt.url, **changes)
    return attempt.wait(5)


# --- The sign-in ---------------------------------------------------------------------------


def test_signing_in_connects_the_account_and_keeps_its_tokens(openai_server):
    attempt = SignIn("ko")
    page = openai_server.browser(attempt.url)

    assert attempt.wait(5) == MINE
    assert page.status_code == 200 and "로그인했습니다" in page.text
    assert chatgpt_auth.account() == MINE
    assert chatgpt_auth.access_token() == "access-1"

    asked = openai_server.asked
    assert asked["client_id"] == "dynamic_agent_client"
    assert asked["agent_name_hint"] == "Experiment Copilot"
    assert asked["ext_agent_host_id"].startswith("urn:uuid:")
    assert asked["code_challenge_method"] == "S256"
    assert "chatgpt.tokens.use.direct" in asked["scope"].split()
    assert asked["resource"] == "https://api.openai.com/v1"
    assert asked["redirect_uri"].startswith("http://127.0.0.1:")
    exchanged = openai_server.sent("/token")[0]["body"]
    assert exchanged["client_id"] == "oaiapp_test"  # the id OpenAI issued, not the first one


@pytest.mark.skipif(os.name == "nt", reason="Windows has no owner-only file mode")
def test_the_file_is_readable_by_its_owner_only(openai_server):
    sign_in(openai_server)

    assert (chatgpt_auth.FOLDER / "chatgpt.json").stat().st_mode & 0o777 == 0o600


def test_only_the_answer_to_this_sign_in_is_taken(openai_server):
    attempt = SignIn("en")

    refused = openai_server.browser(attempt.url, state="someone-elses")
    assert refused.status_code == 400
    assert openai_server.sent("/token") == []  # and the wait goes on
    openai_server.browser(attempt.url)

    assert attempt.wait(5) == MINE


def test_the_listener_answers_only_its_own_address(openai_server):
    attempt = SignIn("en")
    openai_server.asked = {}
    address = attempt._redirect
    other_host = httpx2.get(address, headers={"Host": "evil.example"})
    other_path = httpx2.get(address.replace("/auth/callback", "/"))
    attempt.cancel()

    assert (other_host.status_code, other_path.status_code) == (404, 404)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"error": "access_denied", "code": None}, "declined"),
        ({"error": "<b>odd</b>", "code": None}, r"\(unknown error\)"),
        ({"iss": "https://evil.example"}, "did not come from OpenAI"),
        ({"client_id": None}, "did not complete"),
        ({"client_id": "dynamic_agent_client"}, r"\(client_id\)"),  # registration not done
    ],
)
def test_a_refused_or_strange_answer_saves_nothing(openai_server, changes, message):
    with pytest.raises(LoginError, match=message):
        sign_in(openai_server, **changes)

    assert chatgpt_auth.account() is None
    assert set(saved()) == {"host_id"}


def test_a_refused_code_is_asked_for_once_more_with_the_issued_id(openai_server):
    """Seen with the real server on 2026-12-25; OpenAI documents this way on."""
    openai_server.stale_codes = 1
    attempt = SignIn("en")
    first = openai_server.browser(attempt.url)
    before = dict(openai_server.asked)

    assert first.status_code == 302 and first.headers["location"] == attempt.url
    assert first.headers["referrer-policy"] == "no-referrer"
    assert not attempt.answered.is_set()  # the wait goes on
    assert openai_server.browser(attempt.url).status_code == 200

    assert attempt.wait(5) == MINE
    asked = openai_server.asked
    assert asked["client_id"] == "oaiapp_test" and "agent_name_hint" not in asked
    for name in ("redirect_uri", "ext_agent_host_id", "scope", "resource"):
        assert asked[name] == before[name]
    for name in ("state", "nonce", "code_challenge"):
        assert asked[name] != before[name]


def test_a_code_refused_twice_ends_the_sign_in(openai_server):
    openai_server.stale_codes = 9
    attempt = SignIn("en")
    openai_server.browser(attempt.url)
    openai_server.browser(attempt.url)

    with pytest.raises(LoginError, match=r"\(invalid_grant\)"):
        attempt.wait(5)

    assert len(openai_server.sent("/token")) == 2
    assert set(saved()) == {"host_id"}


def test_a_sign_in_without_the_plan_permission_saves_nothing(openai_server):
    openai_server.scope = "openid profile email offline_access"

    with pytest.raises(LoginError, match="does not allow using your ChatGPT plan"):
        sign_in(openai_server)

    assert chatgpt_auth.account() is None


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://evil.example"},
        {"aud": "another-program"},
        {"exp": 1},
        {"nonce": "another"},
        {"sub": ""},
    ],
)
def test_an_id_token_for_something_else_saves_nothing(openai_server, claims):
    openai_server.claims = claims

    with pytest.raises(LoginError, match="could not be checked"):
        sign_in(openai_server)

    assert chatgpt_auth.account() is None


def test_nobody_signing_in_ends_the_wait_and_a_late_answer_is_not_used(openai_server):
    attempt = SignIn("en")

    with pytest.raises(LoginError, match="not completed in the browser in time"):
        attempt.wait(0)

    query = {"state": attempt._state, "code": "code-1", "client_id": "oaiapp_test"}
    status, _ = attempt.page(query)
    assert status == 400
    assert chatgpt_auth.account() is None


def test_signing_in_again_uses_the_issued_id_and_refuses_another_account(openai_server):
    sign_in(openai_server)
    host = openai_server.asked["ext_agent_host_id"]

    assert sign_in(openai_server) == MINE
    assert openai_server.asked["client_id"] == "oaiapp_test"
    assert openai_server.asked["login_hint"] == "user@example.com"
    assert "agent_name_hint" not in openai_server.asked
    assert openai_server.asked["ext_agent_host_id"] == host

    openai_server.subject = "user-2"
    with pytest.raises(LoginError, match="different ChatGPT account"):
        sign_in(openai_server)
    with pytest.raises(LoginError, match="did not complete"):
        sign_in(openai_server, client_id="oaiapp_other")
    assert chatgpt_auth.account() == MINE


def test_no_token_is_shown_in_errors_or_the_page(openai_server):
    attempt = SignIn("en")
    page = openai_server.browser(attempt.url)
    attempt.wait(5)
    change_saved(expires_at=0)
    openai_server.refusals["token"] = (400, {"error": "refresh-1 refused: access-1"})

    with pytest.raises(LoginError) as error:
        chatgpt_auth.access_token()

    for secret in ("access-1", "refresh-1"):
        assert secret not in page.text + str(error.value)


# --- Renewing and ending -------------------------------------------------------------------


def test_a_token_about_to_end_is_renewed_and_every_part_replaced(openai_server):
    sign_in(openai_server)
    change_saved(expires_at=time.time() + config.TOKEN_REFRESH_SECONDS - 1)

    assert chatgpt_auth.access_token() == "access-2"

    assert saved()["tokens"]["refresh_token"] == "refresh-2"
    assert openai_server.sent("/token")[-1]["body"] == {
        "grant_type": "refresh_token",
        "client_id": "oaiapp_test",
        "refresh_token": "refresh-1",
        "resource": "https://api.openai.com/v1",
    }
    assert chatgpt_auth.access_token() == "access-2"
    assert len(openai_server.sent("/token")) == 2


def test_requests_at_the_same_time_renew_once(openai_server):
    """A refresh token works once: a second refresh with it would end the session."""
    sign_in(openai_server)
    change_saved(expires_at=0)
    found = []
    threads = [
        threading.Thread(target=lambda: found.append(chatgpt_auth.access_token())) for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert found == ["access-2"] * 8
    assert len(openai_server.sent("/token")) == 2


def test_an_ended_session_asks_to_sign_in_again_and_stays_connected(openai_server):
    sign_in(openai_server)
    change_saved(expires_at=0, refresh_token="refresh-used")

    for _ in range(2):
        with pytest.raises(LoginError, match="has ended"):
            chatgpt_auth.access_token()

    assert chatgpt_auth.account() == MINE  # so nothing falls back to an API key by itself
    assert "tokens" not in saved()
    assert len(openai_server.sent("/token")) == 2  # the used-up token is not tried again
    assert sign_in(openai_server) == MINE


@pytest.mark.parametrize(
    ("left", "works"), [(60, True), (-1, False)], ids=["still valid", "already over"]
)
def test_a_passing_problem_keeps_the_session(openai_server, left, works):
    sign_in(openai_server)
    change_saved(expires_at=time.time() + left)
    openai_server.refusals["token"] = (503, {"error": {"code": "server_error"}})

    if works:
        assert chatgpt_auth.access_token() == "access-1"
    else:
        with pytest.raises(LoginError, match=r"did not renew .*\(server_error\)"):
            chatgpt_auth.access_token()

    del openai_server.refusals["token"]
    change_saved(expires_at=0)
    assert chatgpt_auth.access_token() == "access-2"


def test_signing_out_ends_the_session_and_forgets_the_account(openai_server):
    sign_in(openai_server)
    host = saved()["host_id"]

    assert chatgpt_auth.sign_out() is True

    assert openai_server.sent("/revoke")[0]["body"] == {
        "token": "refresh-1",
        "token_type_hint": "refresh_token",
        "client_id": "oaiapp_test",
    }
    assert saved() == {"host_id": host}
    assert chatgpt_auth.account() is None
    assert chatgpt_auth.sign_out() is None
    with pytest.raises(LoginError, match="No ChatGPT account"):
        chatgpt_auth.access_token()


def test_signing_out_says_when_openai_did_not_confirm(openai_server):
    sign_in(openai_server)
    openai_server.refusals["revoke"] = (500, {})

    assert chatgpt_auth.sign_out() is False
    assert chatgpt_auth.account() is None


def test_an_unreadable_file_is_said_so_and_signing_out_clears_it(openai_server):
    chatgpt_auth.FOLDER.mkdir(parents=True)
    (chatgpt_auth.FOLDER / "chatgpt.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(LoginError, match="cannot be read"):
        chatgpt_auth.account()
    assert chatgpt_auth.sign_out() is False
    assert chatgpt_auth.account() is None
    assert sign_in(openai_server) == MINE


def test_an_unreachable_server_is_said_so(monkeypatch):
    monkeypatch.setattr(chatgpt_auth, "TOKEN_URL", "http://127.0.0.1:9/token")

    with pytest.raises(LoginError, match="Could not reach OpenAI"):
        chatgpt_auth.send(chatgpt_auth.TOKEN_URL, {})


# --- The ID token's signature ----------------------------------------------------------------


def claims(**changes) -> dict:
    return {
        "iss": chatgpt_auth.ISSUER,
        "aud": "oaiapp_test",
        "sub": "user-1",
        "exp": 1000,
        "nonce": "n",
    } | changes


def verify(token: str, keys: dict = KEYS, now: float = 900) -> dict:
    return chatgpt_login.verified_claims(token, keys, "oaiapp_test", "n", now)


def test_a_signature_made_by_openssl_is_accepted():
    signature = bytes.fromhex(OPENSSL_SIGNATURE)

    assert chatgpt_login._signed(b"header.claims", signature, MODULUS, EXPONENT)
    assert not chatgpt_login._signed(b"header.claim5", signature, MODULUS, EXPONENT)
    flipped = bytes([signature[0] ^ 1]) + signature[1:]
    assert not chatgpt_login._signed(b"header.claims", flipped, MODULUS, EXPONENT)
    same_number = (int.from_bytes(signature) + MODULUS).to_bytes(257)
    assert not chatgpt_login._signed(b"header.claims", same_number, MODULUS, EXPONENT)


def test_claims_are_returned_only_for_a_token_openai_signed():
    good = signed(claims())
    assert verify(good) == claims()
    assert verify(good, now=1004)["sub"] == "user-1"  # within the leeway of 5 seconds
    header, _, signature = good.split(".")
    other_claims = signed(claims(sub="user-2")).split(".")[1]
    unsigned = f"{b64(json.dumps({'alg': 'none', 'kid': 'test-key'}).encode())}.{other_claims}."
    other_use = {"keys": [KEYS["keys"][0] | {"use": "enc"}]}

    for token, keys, now in [
        (f"{header}.{other_claims}.{signature}", KEYS, 900),
        (unsigned, KEYS, 900),
        (signed(claims(), {"alg": "HS256", "kid": "test-key"}), KEYS, 900),
        (signed(claims(), {"alg": "RS256"}), KEYS, 900),
        (signed(claims(), {"alg": "RS256", "kid": "unknown"}), KEYS, 900),
        (good, {"keys": []}, 900),
        (good, other_use, 900),
        (good, KEYS, 1005),
        (signed(claims(aud=["oaiapp_test", "another"])), KEYS, 900),
        ("None", KEYS, 900),
        ("a.b.c", KEYS, 900),
    ]:
        with pytest.raises(LoginError, match="could not be checked"):
            verify(token, keys, now)
