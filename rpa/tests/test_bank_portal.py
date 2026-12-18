"""RPA bank-portal adapter tests. No browser or network is needed (Phase 9, D42)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bank_portal import (
    OPTIONAL_FIELDS,
    SUPPORTED_FIELDS,
    Credentials,
    PlaywrightBankPortal,
    PortalConfigError,
    PortalSettings,
    PortalSubmissionError,
    PortalUnavailable,
    SelectorProfile,
    _PlaywrightResources,
    field_values,
    load_credentials,
    load_portal_settings,
)

EXAMPLE = Path(__file__).resolve().parent.parent / "selectors.example.json"


class FakePage:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple] = []

    def set_default_timeout(self, timeout_ms: int) -> None:
        self.calls.append(("timeout", timeout_ms))

    def goto(self, url: str) -> None:
        if self.error is not None:
            raise self.error
        self.calls.append(("goto", url))

    def fill(self, selector: str, value: str) -> None:
        self.calls.append(("fill", selector, value))

    def select_option(self, selector: str, value: str) -> None:
        self.calls.append(("select", selector, value))

    def check(self, selector: str) -> None:
        self.calls.append(("check", selector))

    def click(self, selector: str) -> None:
        self.calls.append(("click", selector))

    def wait_for_selector(self, selector: str) -> None:
        self.calls.append(("wait", selector))


def customer():
    return SimpleNamespace(
        full_name="Aung Aung",
        nrc_number="12/ABC(N)123456",
        date_of_birth="1990-01-02",
        phone_number="09771234567",
        address="No. 12, Meiktila",
        branch=SimpleNamespace(value="Meiktila"),
        account_type=SimpleNamespace(value="Savings"),
        initial_deposit=50000,
    )


def test_example_selector_profile_is_valid() -> None:
    profile = SelectorProfile.from_file(EXAMPLE)

    assert set(profile.fields) == set(SUPPORTED_FIELDS)
    assert profile.fields["account_type"].action == "select"
    assert profile.fields["date_of_birth"].date_format == "dmy"
    assert profile.headless is True


def test_optional_deposit_selector_can_be_omitted() -> None:
    import json

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["fields"].pop("initial_deposit")
    profile = SelectorProfile.from_dict(payload)

    assert set(profile.fields) == set(SUPPORTED_FIELDS) - set(OPTIONAL_FIELDS)


def test_profile_rejects_missing_fields_and_bad_urls() -> None:
    import json

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["fields"].pop("account_type")
    with pytest.raises(PortalConfigError, match="missing fields"):
        SelectorProfile.from_dict(payload)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["login_url"] = "file:///etc/passwd"
    with pytest.raises(PortalConfigError, match="http"):
        SelectorProfile.from_dict(payload)


def test_plain_http_urls_are_rejected_unless_explicitly_allowed(monkeypatch) -> None:
    import json

    monkeypatch.delenv("OPENFLOW_RPA_ALLOW_HTTP", raising=False)
    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["login_url"] = "http://bank-portal.example/login"
    with pytest.raises(PortalConfigError, match="must use an https URL"):
        SelectorProfile.from_dict(payload)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["submit_url"] = "http://bank-portal.example/accounts/new"
    with pytest.raises(PortalConfigError, match="must use an https URL"):
        SelectorProfile.from_dict(payload)

    monkeypatch.setenv("OPENFLOW_RPA_ALLOW_HTTP", "1")
    allowed = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    allowed["login_url"] = "http://127.0.0.1:8080/login"
    allowed["submit_url"] = "http://127.0.0.1:8080/accounts/new"
    assert SelectorProfile.from_dict(allowed).login_url == "http://127.0.0.1:8080/login"

    monkeypatch.delenv("OPENFLOW_RPA_ALLOW_HTTP", raising=False)
    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["login_url"] = "http://bank-portal.example/login"
    with pytest.raises(PortalConfigError, match="must use an https URL"):
        SelectorProfile.from_dict(payload)


def test_urls_with_embedded_credentials_are_rejected(monkeypatch) -> None:
    import json

    monkeypatch.delenv("OPENFLOW_RPA_ALLOW_HTTP", raising=False)
    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["login_url"] = "https://worker:portal-password@bank-portal.example/login"
    with pytest.raises(PortalConfigError, match="embedded credentials") as excinfo:
        SelectorProfile.from_dict(payload)
    assert "portal-password" not in str(excinfo.value)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["submit_url"] = "https://worker@bank-portal.example/accounts/new"
    with pytest.raises(PortalConfigError, match="embedded credentials"):
        SelectorProfile.from_dict(payload)


def test_credentials_come_from_env_and_are_redacted(monkeypatch) -> None:
    monkeypatch.delenv("OPENFLOW_RPA_USERNAME", raising=False)
    monkeypatch.delenv("OPENFLOW_RPA_PASSWORD", raising=False)
    with pytest.raises(PortalConfigError, match="OPENFLOW_RPA_USERNAME"):
        load_credentials()

    monkeypatch.setenv("OPENFLOW_RPA_USERNAME", "worker@example.com")
    monkeypatch.setenv("OPENFLOW_RPA_PASSWORD", "super-secret-portal-password")
    credentials = load_credentials()

    assert credentials.username == "worker@example.com"
    assert credentials.password == "super-secret-portal-password"
    assert "super-secret" not in repr(credentials)
    settings = PortalSettings(SelectorProfile.from_file(EXAMPLE), credentials)
    assert "super-secret" not in repr(settings)


def test_field_values_maps_enum_values_to_strings() -> None:
    values = field_values(customer())

    assert values["branch"] == "Meiktila"
    assert values["account_type"] == "Savings"
    assert values["initial_deposit"] == "50000"
    assert set(values) == set(SUPPORTED_FIELDS)

    without_deposit = customer()
    without_deposit.initial_deposit = None
    assert "initial_deposit" not in field_values(without_deposit)


def test_submit_skips_an_absent_optional_deposit() -> None:
    profile = SelectorProfile.from_file(EXAMPLE)
    credentials = Credentials(username="worker@example.com", password="portal-password-1")
    page = FakePage()
    portal = PlaywrightBankPortal(
        PortalSettings(profile, credentials), page_factory=lambda: page
    )
    account = customer()
    account.initial_deposit = None

    portal.submit(account)

    assert not any(
        call[0] == "fill" and call[1] == "#initialDeposit" for call in page.calls
    )
    assert ("fill", "#phoneNumber", "09771234567") in page.calls
    assert ("click", "#saveAccount") in page.calls


def test_submit_works_when_the_profile_omits_the_optional_deposit() -> None:
    import json

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["fields"].pop("initial_deposit")
    profile = SelectorProfile.from_dict(payload)
    credentials = Credentials(username="worker@example.com", password="portal-password-1")
    page = FakePage()
    portal = PlaywrightBankPortal(
        PortalSettings(profile, credentials), page_factory=lambda: page
    )

    portal.submit(customer())

    assert not any(
        call[0] == "fill" and call[1] == "#initialDeposit" for call in page.calls
    )
    assert ("fill", "#fullName", "Aung Aung") in page.calls
    assert ("click", "#saveAccount") in page.calls


def test_submit_logs_in_and_fills_every_field_without_leaking_secrets() -> None:
    profile = SelectorProfile.from_file(EXAMPLE)
    credentials = Credentials(username="worker@example.com", password="portal-password-1")
    page = FakePage()
    portal = PlaywrightBankPortal(
        PortalSettings(profile, credentials), page_factory=lambda: page
    )

    portal.submit(customer())
    portal.submit(customer())  # second call reuses the fake logged-in session

    calls = page.calls
    assert ("fill", "#username", "worker@example.com") in calls
    assert ("fill", "#password", "portal-password-1") in calls
    assert ("fill", "#dateOfBirth", "02/01/1990") in calls
    assert ("select", "#branch", "Meiktila") in calls
    assert ("select", "#accountType", "Savings") in calls
    assert ("fill", "#initialDeposit", "50000") in calls
    assert calls.count(("click", "#saveAccount")) == 2
    assert calls.count(("goto", profile.login_url)) == 1


def test_portal_errors_do_not_expose_credentials_or_customer_values() -> None:
    profile = SelectorProfile.from_file(EXAMPLE)
    credentials = Credentials(username="worker@example.com", password="portal-password-1")
    page = FakePage(error=RuntimeError("phone=09771234567 password=portal-password-1"))
    portal = PlaywrightBankPortal(
        PortalSettings(profile, credentials), page_factory=lambda: page
    )

    with pytest.raises(PortalSubmissionError) as excinfo:
        portal.submit(customer())

    message = str(excinfo.value)
    assert message == "bank portal submission failed"
    assert "portal-password-1" not in message
    assert "09771234567" not in message


def test_profile_file_and_payload_shape_are_validated(tmp_path) -> None:
    import json

    with pytest.raises(PortalConfigError, match="could not be read"):
        SelectorProfile.from_file(tmp_path / "missing.json")

    not_object = tmp_path / "array.json"
    not_object.write_text("[]", encoding="utf-8")
    with pytest.raises(PortalConfigError, match="JSON object"):
        SelectorProfile.from_file(not_object)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["fields"] = []
    with pytest.raises(PortalConfigError, match="fields must be an object"):
        SelectorProfile.from_dict(payload)


def test_profile_rejects_unknown_fields_and_invalid_specs() -> None:
    import json

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["fields"]["extra"] = {"selector": "#extra"}
    with pytest.raises(PortalConfigError, match="unknown field selector"):
        SelectorProfile.from_dict(payload)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["fields"]["full_name"] = "not-an-object"
    with pytest.raises(PortalConfigError, match="must be an object"):
        SelectorProfile.from_dict(payload)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["fields"]["full_name"]["action"] = "press"
    with pytest.raises(PortalConfigError, match="unsupported action"):
        SelectorProfile.from_dict(payload)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["fields"]["date_of_birth"]["date_format"] = "mdy"
    with pytest.raises(PortalConfigError, match="unsupported date_format"):
        SelectorProfile.from_dict(payload)


@pytest.mark.parametrize("timeout", ["15000", True, 100, 120_001])
def test_profile_rejects_invalid_timeouts(timeout) -> None:
    import json

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["timeout_ms"] = timeout
    with pytest.raises(PortalConfigError, match="timeout_ms"):
        SelectorProfile.from_dict(payload)


def test_profile_rejects_invalid_headless_selectors_and_urls() -> None:
    import json

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["headless"] = "yes"
    with pytest.raises(PortalConfigError, match="headless"):
        SelectorProfile.from_dict(payload)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["username_selector"] = ""
    with pytest.raises(PortalConfigError, match="username_selector is required"):
        SelectorProfile.from_dict(payload)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["password_selector"] = "x" * 501
    with pytest.raises(PortalConfigError, match="too long"):
        SelectorProfile.from_dict(payload)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["login_url"] = ""
    with pytest.raises(PortalConfigError, match="login_url is required"):
        SelectorProfile.from_dict(payload)

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    del payload["logged_in_selector"]
    del payload["success_selector"]
    profile = SelectorProfile.from_dict(payload)
    assert profile.logged_in_selector is None
    assert profile.success_selector is None


def test_load_portal_settings_reads_env_and_profile(monkeypatch) -> None:
    monkeypatch.setenv("OPENFLOW_RPA_USERNAME", "worker@example.com")
    monkeypatch.setenv("OPENFLOW_RPA_PASSWORD", "portal-password-1")
    settings = load_portal_settings(EXAMPLE)
    assert settings.profile.fields["phone_number"].selector == "#phoneNumber"
    assert settings.credentials.username == "worker@example.com"


def test_playwright_missing_is_reported_as_unavailable(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "playwright", None)
    portal = PlaywrightBankPortal(
        PortalSettings(
            SelectorProfile.from_file(EXAMPLE),
            Credentials(username="worker@example.com", password="portal-password-1"),
        )
    )
    with (
        pytest.raises(PortalUnavailable, match="Playwright is not installed"),
        portal._browser_page(),
    ):
        pass


def test_resource_cleanup_continues_after_a_close_error() -> None:
    calls: list[str] = []

    def fail_context_close() -> None:
        calls.append("context")
        raise RuntimeError("context close failed")

    resources = _PlaywrightResources(
        SimpleNamespace(stop=lambda: calls.append("playwright")),
        SimpleNamespace(close=lambda: calls.append("browser")),
        SimpleNamespace(close=fail_context_close),
    )

    resources.close()

    assert calls == ["context", "browser", "playwright"]


def test_submit_supports_check_action() -> None:
    import json

    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    payload["fields"]["account_type"] = {"selector": "#agree", "action": "check"}
    profile = SelectorProfile.from_dict(payload)
    page = FakePage()
    portal = PlaywrightBankPortal(
        PortalSettings(
            profile,
            Credentials(username="worker@example.com", password="portal-password-1"),
        ),
        page_factory=lambda: page,
    )
    account = customer()
    account.account_type = "True"

    portal.submit(account)

    assert ("check", "#agree") in page.calls
