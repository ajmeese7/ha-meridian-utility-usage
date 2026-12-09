"""Names and units for supported utilities."""

DOMAIN = "meridian_usage"
CONF_PROVIDER = "provider"
PROVIDERS = {
    "york_electric": ("York Electric daily grid import", "york_electric_grid_import", "kWh", "energy"),
    "ycnga": ("York County Natural Gas billed usage", "ycnga_gas_consumption", "CCF", "volume"),
}
