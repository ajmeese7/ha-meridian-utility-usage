# Meridian Utility Usage

Unofficial Home Assistant integration for Meridian Cooperative utility portals. Supports York Electric daily kWh and York County Natural Gas billed CCF.

| Utility | What you get | Energy statistic |
| --- | --- | --- |
| York Electric Cooperative | Daily grid import in kWh, with up to 90 days of history on a fresh install | `meridian_usage:york_electric_grid_import` |
| York County Natural Gas Authority | Billed gas usage in CCF, recorded on each meter-read date | `meridian_usage:ycnga_gas_consumption` |

The integration checks both portals every 12 hours. It picks up corrections to previously reported values and skips dates with missing readings. Usage is recorded at 23:00 Eastern on the day reported by the utility. Electricity is reported daily and gas by billing period.

## Install

Use Home Assistant 2026.12.1 or newer. This is an experimental custom integration for the two utilities listed above.

[Open this custom repository in Home Assistant Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ajmeese7&repository=ha-meridian-utility-usage&category=integration) and install Meridian Utility Usage. For a manual install, copy `custom_components/meridian_usage` into the `custom_components` directory in your Home Assistant configuration. Restart Home Assistant after installing.

1. In **Settings → Devices & services**, choose **Add integration → Meridian Utility Usage**.
2. Choose your utility and enter its portal credentials. Add a second entry if you use both utilities.
3. In **Energy settings**, choose **York Electric daily grid import** for grid consumption and **York County Natural Gas billed usage** for gas consumption, as applicable.

To upgrade the manually installed prototype, replace its integration files with the new version and restart Home Assistant. Existing entries and Energy statistics IDs carry over. The first successful refresh links your existing history to the account selected by the portal, so use the same accounts during the upgrade.

## Account and data limits

- Each service supports one account per Home Assistant instance. Sign in with the utility account that owns the existing history if Home Assistant prompts you to reauthenticate.
- Home Assistant stores the utility login in its integration configuration. The integration uses the utility’s normal sign-in flow. A portal that requires interactive verification may interrupt automatic refresh.
- Usage follows the resolution and reporting schedule of the utility. Billed gas may remain unchanged until the next bill posts.
- For bug reports, include the utility name, Home Assistant version, and a redacted error message. Keep credentials, account numbers, and raw portal responses private.

## Development

Run the tests with Python 3.14. They use synthetic data and require no portal account.

```sh
python -m pip install aiohttp 'beautifulsoup4>=4.14.3,<5'
python -m unittest discover -s tests -v
```
