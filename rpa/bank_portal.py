"""Configurable Playwright adapter for a banking portal (Phase 9, D42).

Playwright is imported lazily, so configuration validation and tests work without a
browser installed. Portal credentials come from environment variables only; selectors and
URLs come from a JSON profile outside the repository (only `selectors.example.json` is
committed). Error messages never include credentials, URLs or customer values.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

# Core fields every portal profile must map. `initial_deposit` is optional because
# the real M CB printed form has no deposit field (D48).
REQUIRED_FIELDS = (
    "full_name",
    "nrc_number",
    "date_of_birth",
    "phone_number",
    "address",
    "branch",
    "account_type",
)
OPTIONAL_FIELDS = ("initial_deposit",)
SUPPORTED_FIELDS = REQUIRED_FIELDS + OPTIONAL_FIELDS
FIELD_ACTIONS = {"fill", "select", "check"}


class PortalConfigError(Exception):
    """The selector profile or credential environment is incomplete or invalid."""


class PortalUnavailable(Exception):
    """Playwright is not installed or a browser session could not be started."""


class PortalSubmissionError(Exception):
    """The banking portal rejected the login or the account-opening form."""


@dataclass(frozen=True)
class Credentials:
    username: str
    password: str = field(repr=False)

    def __repr__(self) -> str:  # never show the password in logs
        return "Credentials(username=<redacted>, password=<redacted>)"


@dataclass(frozen=True)
class FieldSpec:
    selector: str
    action: str = "fill"
    date_format: str | None = None


@dataclass(frozen=True)
class SelectorProfile:
    login_url: str
    username_selector: str
    password_selector: str
    login_submit_selector: str
    submit_url: str
    fields: dict[str, FieldSpec]
    save_selector: str
    logged_in_selector: str | None = None
    success_selector: str | None = None
    timeout_ms: int = 15_000
    headless: bool = True

    @classmethod
    def from_file(cls, path: str | Path) -> SelectorProfile:
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PortalConfigError("selector profile could not be read") from exc
        if not isinstance(payload, dict):
            raise PortalConfigError("selector profile must be a JSON object")
        return cls.from_dict(payload)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SelectorProfile:
        login_url = _url(payload.get("login_url"), "login_url")
        submit_url = _url(payload.get("submit_url"), "submit_url")
        raw_fields = payload.get("fields")
        if not isinstance(raw_fields, dict):
            raise PortalConfigError("fields must be an object")
        fields: dict[str, FieldSpec] = {}
        for name, spec in raw_fields.items():
            if name not in SUPPORTED_FIELDS:
                raise PortalConfigError(f"unknown field selector: {name}")
            if not isinstance(spec, dict):
                raise PortalConfigError(f"field selector for {name} must be an object")
            selector = _selector(spec.get("selector"), f"fields.{name}.selector")
            action = str(spec.get("action", "fill"))
            if action not in FIELD_ACTIONS:
                raise PortalConfigError(f"unsupported action for {name}: {action}")
            date_format = spec.get("date_format")
            if date_format is not None and date_format not in {"iso", "dmy"}:
                raise PortalConfigError(f"unsupported date_format for {name}")
            fields[name] = FieldSpec(
                selector=selector, action=action, date_format=date_format
            )
        missing = [name for name in REQUIRED_FIELDS if name not in fields]
        if missing:
            raise PortalConfigError(
                "selector profile is missing fields: " + ", ".join(missing)
            )
        timeout = payload.get("timeout_ms", 15_000)
        if isinstance(timeout, bool) or not isinstance(timeout, int):
            raise PortalConfigError("timeout_ms must be an integer")
        if not 500 <= timeout <= 120_000:
            raise PortalConfigError("timeout_ms must be between 500 and 120000")
        headless = payload.get("headless", True)
        if not isinstance(headless, bool):
            raise PortalConfigError("headless must be true or false")
        return cls(
            login_url=login_url,
            username_selector=_selector(
                payload.get("username_selector"), "username_selector"
            ),
            password_selector=_selector(
                payload.get("password_selector"), "password_selector"
            ),
            login_submit_selector=_selector(
                payload.get("login_submit_selector"), "login_submit_selector"
            ),
            logged_in_selector=_optional_selector(
                payload.get("logged_in_selector"), "logged_in_selector"
            ),
            submit_url=submit_url,
            fields=fields,
            save_selector=_selector(payload.get("save_selector"), "save_selector"),
            success_selector=_optional_selector(
                payload.get("success_selector"), "success_selector"
            ),
            timeout_ms=timeout,
            headless=headless,
        )


@dataclass(frozen=True)
class PortalSettings:
    profile: SelectorProfile
    credentials: Credentials

    def __repr__(self) -> str:
        return "PortalSettings(profile=<validated>, credentials=<redacted>)"


_ALLOW_HTTP_VALUES = {"1", "true", "yes", "on"}


def _allow_http() -> bool:
    """Plain HTTP is refused unless explicitly enabled for an isolated test portal."""
    return os.environ.get("OPENFLOW_RPA_ALLOW_HTTP", "").strip().lower() in _ALLOW_HTTP_VALUES


def _url(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PortalConfigError(f"{name} is required")
    cleaned = value.strip()
    parsed = urlparse(cleaned)
    if parsed.username is not None or parsed.password is not None:
        raise PortalConfigError(f"{name} must not contain embedded credentials")
    allowed = {"https", "http"} if _allow_http() else {"https"}
    if parsed.scheme not in allowed or not parsed.netloc or not parsed.hostname:
        if parsed.scheme == "http":
            raise PortalConfigError(
                f"{name} must use an https URL "
                "(OPENFLOW_RPA_ALLOW_HTTP=1 only for an isolated test portal)"
            )
        raise PortalConfigError(f"{name} must be an https URL")
    return cleaned


def _selector(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PortalConfigError(f"{name} is required")
    if len(value) > 500:
        raise PortalConfigError(f"{name} is too long")
    return value.strip()


def _optional_selector(value: Any, name: str) -> str | None:
    if value is None or value == "":
        return None
    return _selector(value, name)


def load_credentials() -> Credentials:
    """Read the banking portal login from the worker environment only."""
    username = os.environ.get("OPENFLOW_RPA_USERNAME", "").strip()
    password = os.environ.get("OPENFLOW_RPA_PASSWORD", "")
    if not username or not password:
        raise PortalConfigError(
            "OPENFLOW_RPA_USERNAME and OPENFLOW_RPA_PASSWORD are required in the "
            "RPA worker environment"
        )
    return Credentials(username=username, password=password)


def load_portal_settings(profile_path: str | Path) -> PortalSettings:
    return PortalSettings(
        profile=SelectorProfile.from_file(profile_path),
        credentials=load_credentials(),
    )


def field_values(customer: Any) -> dict[str, str]:
    """Convert an approved customer record to portal field strings (D48).

    Absent optional fields such as `initial_deposit` are omitted so the worker leaves
    that portal control untouched when the real printed form did not provide it.
    """
    values: dict[str, str] = {}
    for name in SUPPORTED_FIELDS:
        value = getattr(customer, name, None)
        if value is None:
            if name in OPTIONAL_FIELDS:
                continue
            value = ""
        elif hasattr(value, "value"):  # StrEnum Branch / AccountType
            value = value.value
        values[name] = str(value)
    return values


def _format_value(value: str, spec: FieldSpec) -> str:
    if spec.date_format == "dmy" and len(value) == 10 and value[4] == "-":
        year, month, day = value.split("-")
        return f"{day}/{month}/{year}"
    return value


class _Page(Protocol):
    def goto(self, url: str) -> None: ...
    def fill(self, selector: str, value: str) -> None: ...
    def select_option(self, selector: str, value: str) -> None: ...
    def check(self, selector: str) -> None: ...
    def click(self, selector: str) -> None: ...
    def wait_for_selector(self, selector: str) -> None: ...
    def set_default_timeout(self, timeout_ms: int) -> None: ...


class _PlaywrightResources:
    def __init__(self, playwright: Any, browser: Any, context: Any) -> None:
        self._playwright = playwright
        self._browser = browser
        self._context = context

    def close(self) -> None:
        for close in (
            self._context.close,
            self._browser.close,
            self._playwright.stop,
        ):
            with suppress(Exception):  # cleanup must continue
                close()


class PlaywrightBankPortal:
    """Submit approved customers through a selector-driven browser workflow.

    Each `submit` call opens its own Playwright session, because the worker invokes
    `submit` in a thread pool and Playwright's synchronous API is bound to its creating
    thread. A failure raises `PortalSubmissionError`; the worker records only the
    exception class name, so no customer value or credential can reach `rpa_logs`.
    """

    def __init__(
        self,
        settings: PortalSettings,
        *,
        page_factory: Any | None = None,
    ) -> None:
        self._settings = settings
        self._page_factory = page_factory
        self._test_page: _Page | None = None
        self._test_logged_in = False

    @contextmanager
    def _browser_page(self) -> Iterator[_Page]:
        if self._page_factory is not None:
            if self._test_page is None:
                self._test_page = self._page_factory()
                self._test_page.set_default_timeout(self._settings.profile.timeout_ms)
            yield self._test_page
            return
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise PortalUnavailable(
                "Playwright is not installed; install rpa/requirements.txt"
            ) from exc
        resources: _PlaywrightResources | None = None
        try:
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(
                headless=self._settings.profile.headless
            )
            context = browser.new_context()
            resources = _PlaywrightResources(playwright, browser, context)
            page = context.new_page()
            page.set_default_timeout(self._settings.profile.timeout_ms)
            yield page
        except PortalSubmissionError:
            raise
        except Exception as exc:
            raise PortalUnavailable("browser session could not be started") from exc
        finally:
            if resources is not None:
                resources.close()

    def _login(self, page: _Page) -> None:
        profile = self._settings.profile
        page.goto(profile.login_url)
        page.fill(profile.username_selector, self._settings.credentials.username)
        page.fill(profile.password_selector, self._settings.credentials.password)
        page.click(profile.login_submit_selector)
        if profile.logged_in_selector:
            page.wait_for_selector(profile.logged_in_selector)

    def submit(self, customer: Any) -> None:
        try:
            with self._browser_page() as page:
                if self._page_factory is not None and self._test_logged_in:
                    pass
                else:
                    self._login(page)
                    if self._page_factory is not None:
                        self._test_logged_in = True
                profile = self._settings.profile
                page.goto(profile.submit_url)
                values = field_values(customer)
                for name, spec in profile.fields.items():
                    if name not in values:
                        continue
                    value = _format_value(values[name], spec)
                    if spec.action == "fill":
                        page.fill(spec.selector, value)
                    elif spec.action == "select":
                        page.select_option(spec.selector, value)
                    elif value.strip().lower() in {"true", "1", "yes"}:
                        page.check(spec.selector)
                page.click(profile.save_selector)
                if profile.success_selector:
                    page.wait_for_selector(profile.success_selector)
        except PortalSubmissionError:
            raise
        except Exception as exc:
            raise PortalSubmissionError("bank portal submission failed") from exc


__all__ = [
    "FIELD_ACTIONS",
    "OPTIONAL_FIELDS",
    "REQUIRED_FIELDS",
    "SUPPORTED_FIELDS",
    "Credentials",
    "FieldSpec",
    "PlaywrightBankPortal",
    "PortalConfigError",
    "PortalSettings",
    "PortalSubmissionError",
    "PortalUnavailable",
    "SelectorProfile",
    "field_values",
    "load_credentials",
    "load_portal_settings",
]
