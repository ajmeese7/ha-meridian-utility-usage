"""Read the Meridian member portal using its normal customer login form."""

from datetime import date, datetime, timedelta
from decimal import Decimal
import json
import re
from urllib.parse import urljoin

from aiohttp import ClientSession, FormData
from bs4 import BeautifulSoup
from yarl import URL

from .history import METER_TIMEZONE, UsageDataError, electric_usage, gas_usage

LOGIN_PATH = "/onlineportal/Customer-Login"
ELECTRIC_PATH = "/onlineportal/My-Account/Usage-History"
GAS_PATH = "/onlineportal/My-Account/Account-History"
ELECTRIC_DATA_PATH = "/onlineportal/DesktopModules/MeterUsage/API/MeterData.aspx/GetDailyUsageData"
GAS_DATA_PATH = "/onlineportal/DesktopModules/PortalApi/Api/AccountHistoryController.aspx/GetAccountHistory"

PORTALS = {
    "york_electric": "https://www2.yorkelectric.net",
    "ycnga": "https://my.ycnga.com",
}


class PortalAuthError(Exception):
    """The portal requires fresh credentials or interactive verification."""


class PortalAccountMismatch(PortalAuthError):
    """The signed-in account differs from the account linked to this history."""


def login_form(html, username, password):
    """Retain the form's own state and supply its normal sign-in controls."""
    soup = BeautifulSoup(html, "html.parser")
    form = soup.select_one("form#Form")
    if form is None:
        raise PortalAuthError("The portal did not show its normal sign-in form")
    user = form.select_one("input#txtUsername")
    secret = form.select_one("input#txtPassword")
    submit = form.select_one("input[type=submit][id$=_btnLogin]")
    if any(control is None or not control.get("name") for control in (user, secret, submit)):
        raise PortalAuthError("The portal sign-in form has changed")
    fields = [
        (control["name"], control.get("value", ""))
        for control in form.select("input[type=hidden][name]:not([disabled])")
    ]
    fields.extend([
        (user["name"], username),
        (secret["name"], password),
        (submit["name"], submit.get("value", "Sign In")),
    ])
    return form.get("action", LOGIN_PATH), fields


def selected_account(html):
    """Use the account picked by the portal after normal sign-in."""
    element = BeautifulSoup(html, "html.parser").select_one("#idviewall")
    accounts = set(re.findall(r"\b\d+-\d{3}\b", element.get_text(" ", strip=True))) if element else set()
    if len(accounts) != 1:
        raise UsageDataError("The portal did not select exactly one utility account")
    return accounts.pop()


def electric_payload(account, today):
    """Request the past 90 days, ending on the last completed day."""
    return {
        "keymbr": account.rsplit("-", 1)[0],
        "MemberSep": account,
        "StartDate": (today - timedelta(days=90)).strftime("%m/%d/%Y"),
        "EndDate": (today - timedelta(days=1)).strftime("%m/%d/%Y"),
        "IsEnergy": "false",
        "IsPPM": "false",
        "IsCostEnable": "3",
    }


def electric_response(body):
    """Decode the normal usage response and reject missing or changed data."""
    try:
        rows = json.loads(body)["d"]["Items"]
        if not isinstance(rows, list):
            raise TypeError
        return electric_usage(rows)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        if isinstance(error, UsageDataError):
            raise
        raise UsageDataError("The electric portal did not return supported daily kWh") from error


def gas_payload(account):
    """Request the history the YCNGA portal loads on opening Account History."""
    return {
        "key": account.rsplit("-", 1)[0].zfill(8),
        "mbrSep": account,
        "date": "",
        "from": "pageLoad",
        "param422": "2",
        "isPPM": "0",
    }


def gas_response(body):
    """Read the billed CCF from the gas portal's shared billing schema."""
    try:
        rows = json.loads(body)["d"]["BillHistory"]["HistoryItems"]
        if not isinstance(rows, list):
            raise TypeError
        # Meridian calls this field TotalKwh even when the portal displays CCF.
        return gas_usage((row["MeterReadDate"], row["TotalKwh"]) for row in rows)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        if isinstance(error, UsageDataError):
            raise
        raise UsageDataError("The gas portal did not return supported billed CCF") from error


class MeridianPortal:
    """One authenticated, cookie-isolated utility portal."""

    def __init__(self, session: ClientSession, provider: str, username: str, password: str):
        self.session = session
        self.provider = provider
        self.origin = PORTALS[provider]
        self._username = username
        self._password = password

    async def _page(self, method, target, **kwargs):
        url = urljoin(self.origin, target)
        base = URL(self.origin)
        for _ in range(6):
            if URL(url).origin() != base:
                raise PortalAuthError("The utility login redirected to a different site")
            async with self.session.request(method, url, allow_redirects=False, **kwargs) as response:
                if response.status in {401, 403}:
                    raise PortalAuthError("The portal declined the session")
                if response.status in {301, 302, 303, 307, 308}:
                    location = response.headers.get("Location")
                    if not location:
                        raise PortalAuthError("The portal returned an incomplete redirect")
                    if method != "GET" and response.status in {307, 308}:
                        raise PortalAuthError("The portal asked to resend the sign-in form")
                    url = urljoin(url, location)
                    method, kwargs = "GET", {}
                    continue
                response.raise_for_status()
                return response.url, await response.text()
        raise PortalAuthError("The portal sign-in did not complete")

    async def _login(self):
        _, page = await self._page("GET", LOGIN_PATH)
        action, fields = login_form(page, self._username, self._password)
        data = FormData(default_to_multipart=True)
        for name, value in fields:
            data.add_field(name, value)
        url, _ = await self._page("POST", action, data=data)
        if url.path.rstrip("/").lower() == LOGIN_PATH.lower():
            raise PortalAuthError("Sign-in failed or the portal requires interactive verification")

    async def readings(self, expected_account: str | None) -> tuple[str, dict[date, Decimal]]:
        """Read usage for the selected account if it matches the linked account."""
        path = ELECTRIC_PATH if self.provider == "york_electric" else GAS_PATH
        url, page = await self._page("GET", path)
        if url.path.rstrip("/").lower() == LOGIN_PATH.lower():
            await self._login()
            url, page = await self._page("GET", path)
        if url.path.rstrip("/").lower() != path.lower():
            raise PortalAuthError("The portal did not open the account's usage page")
        account = selected_account(page)
        if expected_account is not None and account != expected_account:
            raise PortalAccountMismatch("The portal selected a different utility account")
        if self.provider == "york_electric":
            data_path = ELECTRIC_DATA_PATH
            payload = electric_payload(account, datetime.now(METER_TIMEZONE).date())
            parse = electric_response
        else:
            data_path = GAS_DATA_PATH
            payload = gas_payload(account)
            parse = gas_response
        _, body = await self._page(
            "POST",
            data_path,
            json=payload,
            headers={"Origin": self.origin, "Referer": str(url), "X-Requested-With": "XMLHttpRequest"},
        )
        return account, parse(body)
