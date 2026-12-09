"""Verify the request and response shapes without a utility login."""

from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import AsyncMock, call
from yarl import URL

package = ModuleType("meridian_usage")
package.__path__ = [str(Path(__file__).parents[1] / "custom_components/meridian_usage")]
sys.modules["meridian_usage"] = package

from meridian_usage import history, portal


class PortalTests(unittest.TestCase):
    def test_real_form_field_names_are_preserved(self):
        html = """<form id="Form" action="/onlineportal/Customer-Login">
        <input type="hidden" name="__VIEWSTATE" value="state-example">
        <input id="txtUsername" name="prefix$txtUsername">
        <input id="txtPassword" type="password" name="prefix$txtPassword">
        <input id="dnn_test_btnLogin" type="submit" name="prefix$btnLogin" value="Sign In">
        </form>"""
        action, values = portal.login_form(html, "user-example", "password-example")
        self.assertEqual(action, portal.LOGIN_PATH)
        self.assertEqual(dict(values), {
            "__VIEWSTATE": "state-example",
            "prefix$txtUsername": "user-example",
            "prefix$txtPassword": "password-example",
            "prefix$btnLogin": "Sign In",
        })

    def test_daily_request_uses_last_completed_date(self):
        account = portal.selected_account('<div id="idviewall">12345678-001 A Street</div>')
        body = portal.electric_payload(account, date(2026, 12, 9))
        self.assertEqual(body["keymbr"], "12345678")
        self.assertEqual(body["MemberSep"], "12345678-001")
        self.assertEqual(body["StartDate"], "09/10/2026")
        self.assertEqual(body["EndDate"], "12/08/2026")

    def test_daily_response_uses_aspx_wrapper_and_ignores_missing_dates(self):
        body = json.dumps({"d": {"Items": [
            {"DAILYTIMESTAMPFORMAT": "11/08/2026", "TOTALENERGY": None},
            {"DAILYTIMESTAMPFORMAT": "11/09/2026", "TOTALENERGY": "7"},
        ]}})
        self.assertEqual(portal.electric_response(body), {date(2026, 11, 9): Decimal(7)})

    def test_empty_or_changed_daily_response_is_rejected(self):
        with self.assertRaises(history.UsageDataError):
            portal.electric_response('{"d":{"Items":[]}}')
        with self.assertRaises(history.UsageDataError):
            portal.electric_response('{"d":{"OtherResults":[]}}')

    def test_gas_request_pads_only_the_base_account(self):
        self.assertEqual(portal.gas_payload("123456-001"), {
            "key": "00123456",
            "mbrSep": "123456-001",
            "date": "",
            "from": "pageLoad",
            "param422": "2",
            "isPPM": "0",
        })

    def test_billing_response_reads_total_usage_by_meter_date(self):
        body = json.dumps({"d": {"BillHistory": {"HistoryItems": [
            {"BillingDate": "02/11/26", "MeterReadDate": "02/10/26", "TotalKwh": "17", "NetKWH": "16"},
            {"BillingDate": "01/10/26", "MeterReadDate": "01/09/26", "TotalKwh": "0"},
        ]}}})
        self.assertEqual(portal.gas_response(body), {
            date(2026, 1, 9): Decimal(0),
            date(2026, 2, 10): Decimal(17),
        })

    def test_gas_response_rejects_a_changed_billing_schema(self):
        with self.assertRaises(history.UsageDataError):
            portal.gas_response('{"d":{"BillHistory":{"HistoryItems":[{"NetKWH":"12"}]}}}')


class PortalAccountTests(unittest.IsolatedAsyncioTestCase):
    async def test_account_change_stops_before_fetching_history(self):
        client = portal.MeridianPortal(None, "ycnga", "sample-user", "sample-password")
        url = URL(client.origin + portal.GAS_PATH)
        client._page = AsyncMock(return_value=(url, '<span id="idviewall">123456-002</span>'))

        with self.assertRaises(portal.PortalAccountMismatch):
            await client.readings("123456-001")

        client._page.assert_awaited_once_with("GET", portal.GAS_PATH)

    async def test_expired_session_signs_in_and_reads_the_linked_account(self):
        client = portal.MeridianPortal(None, "ycnga", "sample-user", "sample-password")
        login_url = URL(client.origin + portal.LOGIN_PATH)
        usage_url = URL(client.origin + portal.GAS_PATH)
        data_url = URL(client.origin + portal.GAS_DATA_PATH)
        client._page = AsyncMock(side_effect=[
            (login_url, ""),
            (usage_url, '<span id="idviewall">123456-001</span>'),
            (data_url, '{"d":{"BillHistory":{"HistoryItems":[{"MeterReadDate":"02/10/25","TotalKwh":"17"}]}}}'),
        ])
        client._login = AsyncMock()

        self.assertEqual(await client.readings("123456-001"), (
            "123456-001", {date(2025, 2, 10): Decimal(17)},
        ))
        client._login.assert_awaited_once()
        self.assertEqual(client._page.await_args_list[:2], [call("GET", portal.GAS_PATH)] * 2)
        self.assertEqual(client._page.await_args.args, ("POST", portal.GAS_DATA_PATH))


if __name__ == "__main__":
    unittest.main()
