"""`expcopilot login`, `logout` and the screen's AI connection (docs/IMPLEMENTATION_PLAN.md
§4.6, D-79)."""

import threading
import time
from types import SimpleNamespace

import pytest
from fake_openai import streamed
from fakes import text
from test_chatgpt_login import MINE, change_saved, sign_in
from test_cli_ui import request, screen, start, wait  # noqa: F401
from typer.testing import CliRunner

from experiment_copilot import cli_login, config
from experiment_copilot.agent import chatgpt_auth
from experiment_copilot.cli import app

runner = CliRunner()


@pytest.fixture
def user(openai_server, monkeypatch):
    """The user signs in when the browser opens."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def opened(address):
        threading.Thread(target=openai_server.browser, args=(address,), daemon=True).start()

    monkeypatch.setattr(cli_login.webbrowser, "open", opened)
    return openai_server


def test_login_and_logout(user):
    result = runner.invoke(app, ["login"])

    assert result.exit_code == 0, result.output
    assert "Signed in as user@example.com" in result.output
    assert "https://chatgpt.com/settings/usage" in result.output
    assert "access-1" not in result.output and "refresh-1" not in result.output
    assert chatgpt_auth.account() == MINE

    result = runner.invoke(app, ["logout"])
    assert result.exit_code == 0 and "is disconnected" in result.output
    assert chatgpt_auth.account() is None
    assert "No ChatGPT account is connected" in runner.invoke(app, ["logout"]).output


def test_login_that_nobody_completes_fails(user, monkeypatch):
    monkeypatch.setattr(cli_login.webbrowser, "open", lambda address: None)
    monkeypatch.setattr(config, "LOGIN_WAIT_SECONDS", 0)

    result = runner.invoke(app, ["login"])

    assert result.exit_code == 1
    assert "not completed in the browser in time" in result.output


def test_login_can_be_stopped_and_only_print_the_address(user, monkeypatch):
    opened = []
    monkeypatch.setattr(cli_login.webbrowser, "open", opened.append)

    def interrupted(self, seconds):
        self.cancel()
        raise KeyboardInterrupt

    monkeypatch.setattr(cli_login.SignIn, "wait", interrupted)

    result = runner.invoke(app, ["login", "--no-browser"])

    assert result.exit_code == 130
    assert opened == [] and f"{user.url}/authorize?" in result.output


# --- The screen --------------------------------------------------------------------------------


def settled(base):
    """The state once no sign-in is waiting."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        _, found = request(f"{base}/api/llm")
        if not found["signing_in"]:
            return found
        time.sleep(0.02)
    raise AssertionError("still signing in")


def test_the_screen_says_what_it_uses(screen, openai_server, monkeypatch):  # noqa: F811
    base, _ = screen
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    status, found = request(f"{base}/api/llm")
    assert status == 200 and found["kind"] == "none" and found["error"] == ""
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-a-real-secret")
    assert request(f"{base}/api/llm")[1]["kind"] == "api_key"

    sign_in(openai_server)
    found = request(f"{base}/api/llm")[1]
    assert (found["kind"], found["email"], found["ended"]) == ("chatgpt", MINE.email, False)
    change_saved(expires_at=0, refresh_token="refresh-used")
    with pytest.raises(chatgpt_auth.LoginError):
        chatgpt_auth.access_token()
    found = request(f"{base}/api/llm")[1]
    assert (found["kind"], found["ended"]) == ("chatgpt", True)  # not the API key by itself


def test_signing_in_on_the_screen_talking_and_disconnecting(user, screen):  # noqa: F811
    base, _ = screen
    _, waiting = request(f"{base}/api/llm/login", {})
    assert waiting["signing_in"] and waiting["url"].startswith(f"{user.url}/authorize?")
    _, newer = request(f"{base}/api/llm/login", {})  # the first one is given up
    assert newer["url"] != waiting["url"]
    user.browser(newer["url"])

    found = settled(base)
    assert (found["kind"], found["email"], found["error"]) == ("chatgpt", MINE.email, "")
    user.streams.append(streamed(text("무엇을 바꾸나요?")))
    cid = start(base, request="버튼을 바꾸면 가입이 늘까?")
    events, waiting_for, _ = wait(base, cid)
    assert waiting_for == "message" and events[-1]["text"] == "무엇을 바꾸나요?"
    request(f"{base}/api/conversations/{cid}/stop", {})

    _, after = request(f"{base}/api/llm/logout", {})
    assert after["kind"] == "none" and after["message"] == "ChatGPT 계정 연결을 해제했습니다."


def test_the_screen_shows_why_a_sign_in_failed(user, screen):  # noqa: F811
    base, _ = screen
    _, waiting = request(f"{base}/api/llm/login", {})
    user.browser(waiting["url"], error="access_denied", code=None)

    found = settled(base)

    assert found["kind"] == "none" and "허용하지 않았습니다" in found["error"]
    status, refused = request(f"{base}/api/conversations", {"request": "버튼?"})
    assert status == 400 and "expcopilot login" in refused["error"]


def test_a_sign_in_that_ends_while_the_state_is_read(openai_server, monkeypatch):
    """The end never shows without its reason: the screen stops asking once it sees it."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    connection = cli_login.Connection("en", browser=False)
    attempt = SimpleNamespace(url="https://example.com/authorize", wait=None)
    connection._attempt = attempt

    def declined(seconds):
        raise chatgpt_auth.LoginError("The sign-in was declined. Nothing was saved.")

    attempt.wait = declined
    monkeypatch.setattr(chatgpt_auth, "account", lambda: connection._wait(attempt))

    during, after = connection.state(), connection.state()

    assert during["signing_in"] and during["error"] == ""
    assert not after["signing_in"] and "declined" in after["error"]


def test_another_site_cannot_start_a_sign_in(user, screen):  # noqa: F811
    base, _ = screen
    forged = {"Content-Type": "text/plain"}

    assert request(f"{base}/api/llm/login", raw=b"{}", headers=forged)[0] == 415
    assert request(f"{base}/api/llm", headers={"Host": "evil.example"})[0] == 403
