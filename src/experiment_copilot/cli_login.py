"""The `login` and `logout` commands and the screen's AI connection
(docs/IMPLEMENTATION_PLAN.md §4.6, D-79).

The user signs in on OpenAI's own page; this program never sees a password. What is used
(the ChatGPT plan or an API key) is always shown, and never changes by itself.
"""

import os
import threading
import webbrowser
from http import HTTPStatus
from typing import Annotated

import typer

from experiment_copilot import cli, config, text
from experiment_copilot.agent import chatgpt_auth
from experiment_copilot.agent.chatgpt_auth import LoginError
from experiment_copilot.agent.chatgpt_login import SignIn
from experiment_copilot.agent.client import USAGE_URL
from experiment_copilot.cli_ui_design import ApiError

HELP = cli.HELP


@cli.app.command(
    "login",
    help=HELP("Use your ChatGPT plan instead of an API key: sign in with ChatGPT in the browser."),
)
def login_command(
    browser: Annotated[
        bool,
        typer.Option(
            "--browser/--no-browser",
            help=HELP("Open the browser (with --no-browser, only print the address)."),
        ),
    ] = True,
) -> None:
    lang = config.env_language()
    t = text.translator(lang)
    try:
        attempt = SignIn(lang)
        typer.echo(
            t(
                "Sign in to ChatGPT in the browser of this computer and allow Experiment "
                "Copilot to use your plan. The address, if no page opens:"
            )
        )
        typer.echo(attempt.url)
        if browser:
            webbrowser.open(attempt.url)
        account = attempt.wait(config.LOGIN_WAIT_SECONDS)
    except LoginError as error:
        cli._fail(t(error.template, **error.values), lang)
    except KeyboardInterrupt:
        typer.echo(t("Stopped. The sign-in was not completed."))
        raise typer.Exit(130) from None
    typer.echo(
        t(
            "Signed in as {email}. The design conversation and the AI interpretation now use "
            "your ChatGPT plan.",
            email=account.email or "ChatGPT",
        )
    )
    typer.echo(t("Manage usage: {url}", url=USAGE_URL))


@cli.app.command("logout", help=HELP("Disconnect the ChatGPT account from this computer."))
def logout_command() -> None:
    lang = config.env_language()
    try:
        typer.echo(signed_out(lang))
    except LoginError as error:
        cli._fail(text.tr(lang, error.template, **error.values), lang)


def signed_out(lang: str) -> str:
    """Disconnect, and say what happened."""
    t = text.translator(lang)
    confirmed = chatgpt_auth.sign_out()
    if confirmed is None:
        return t("No ChatGPT account is connected.")
    if confirmed:
        return t("The ChatGPT account is disconnected.")
    return t(
        "The ChatGPT account is removed from this computer, but OpenAI did not confirm that "
        "the session ended. You can end it in ChatGPT's settings."
    )


class Connection:
    """The local screen's AI connection: what is used now, and one sign-in at a time."""

    def __init__(self, lang: str, browser: bool) -> None:
        self.lang = lang
        self.browser = browser
        self._lock = threading.Lock()
        self._attempt: SignIn | None = None
        self._error = ""

    def state(self) -> dict:
        # Read together, and before the account: a sign-in may end at any moment, and its
        # end must never show without its reason or its account.
        with self._lock:
            attempt, error = self._attempt, self._error
        kind, email, ended = "none", "", False
        try:
            account = chatgpt_auth.account()
            if account is not None:
                kind, email, ended = "chatgpt", account.email, chatgpt_auth.session_ended()
        except LoginError as problem:
            error = self._say(problem)
        if kind == "none" and os.environ.get("OPENAI_API_KEY"):
            kind = "api_key"
        return {
            "kind": kind,
            "email": email,
            "ended": ended,
            "signing_in": attempt is not None,
            "url": attempt.url if attempt is not None else "",
            "error": error,
            "usage": USAGE_URL,
        }

    def login(self) -> dict:
        """Start a sign-in, in place of one that is still waiting."""
        with self._lock:
            if self._attempt is not None:
                self._attempt.cancel()
            try:
                self._attempt = SignIn(self.lang)
            except LoginError as error:
                self._attempt = None
                raise ApiError(HTTPStatus.BAD_REQUEST, self._say(error)) from None
            self._error = ""
            attempt = self._attempt
        threading.Thread(target=self._wait, args=(attempt,), daemon=True).start()
        if self.browser:
            webbrowser.open(attempt.url)
        return self.state()

    def logout(self) -> dict:
        try:
            message = signed_out(self.lang)
        except LoginError as error:
            raise ApiError(HTTPStatus.BAD_REQUEST, self._say(error)) from None
        with self._lock:
            self._error = ""
        return self.state() | {"message": message}

    def _wait(self, attempt: SignIn) -> None:
        error = ""
        try:
            attempt.wait(config.LOGIN_WAIT_SECONDS)
        except LoginError as problem:
            error = self._say(problem)
        with self._lock:
            if self._attempt is attempt:  # not replaced by a newer one
                self._attempt, self._error = None, error

    def _say(self, error: LoginError) -> str:
        return text.tr(self.lang, error.template, **error.values)
