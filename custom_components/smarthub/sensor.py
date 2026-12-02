"""SmartHub sensors."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import ms_to_date
from .const import BASE, DOMAIN
from .coordinator import SmartHubCoordinator

DEVICE_INFO = DeviceInfo(
    identifiers={(DOMAIN, "lumbee_river_smarthub")},
    name="Lumbee River EMC (SmartHub)",
    manufacturer="Lumbee River EMC / RIVR Tech",
    model="SmartHub/Bidgely",
    configuration_url=BASE + "/ui/",
    entry_type=DeviceEntryType.SERVICE,
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: SmartHubCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            SmartHubSensor(coordinator, "current_usage"),
            SmartHubSensor(coordinator, "last_bill"),
            SmartHubSensor(coordinator, "account"),
        ]
    )


def _appliances(cycle: dict) -> dict:
    """Native dict: {category: {kwh, cost, pct}} — ApexCharts-friendly."""
    return {
        a["category"]: {"kwh": a["usage"], "cost": a["cost"], "pct": a.get("percentage")}
        for a in cycle.get("itemizationDetailsList", [])
    }


class SmartHubSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: SmartHubCoordinator, kind: str) -> None:
        super().__init__(coordinator)
        self._kind = kind
        self._attr_unique_id = f"lumbee_river_smarthub_{kind}"
        self._attr_device_info = DEVICE_INFO
        if kind == "current_usage":
            self._attr_name = "Current cycle usage"
            self._attr_native_unit_of_measurement = "kWh"
            self._attr_icon = "mdi:lightning-bolt"
        elif kind == "last_bill":
            self._attr_name = "Last bill usage"
            self._attr_native_unit_of_measurement = "kWh"
            self._attr_icon = "mdi:file-document-outline"
        else:
            self._attr_name = "Amount due"
            self._attr_native_unit_of_measurement = "$"
            self._attr_icon = "mdi:cash"

    @property
    def native_value(self):
        data = self.coordinator.data
        if self._kind == "current_usage":
            return data["projection"].get("currentConsumption")
        if self._kind == "last_bill":
            return data["cycles"][-1].get("consumption") if data["cycles"] else None
        return data["account"].get("amountDue")

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if self._kind == "current_usage":
            proj = data["projection"]
            return {
                "cost_so_far_usd": proj.get("currentPrice"),
                "projected_bill_usd": proj.get("projectionPrice"),
                "projected_kwh": proj.get("projectionConsumption"),
                "days_left_in_cycle": proj.get("daysLeft"),
                "cycle_start": proj.get("billStartDateFormatted"),
                "cycle_end": proj.get("billEndDateFormatted"),
                "average_bill_usd": proj.get("averageBillingPrice"),
                "average_kwh": proj.get("averageBillingConsumption"),
                "appliance_breakdown": _appliances(data["cycles"][-1]) if data["cycles"] else {},
                "daily_usage": data["daily"],
            }
        if self._kind == "last_bill":
            last = data["cycles"][-1] if data["cycles"] else {}
            return {
                "bill_cost_usd": last.get("cost"),
                "cycle_start": last.get("intervalStartDateFormatted"),
                "cycle_end": last.get("intervalEndDateFormatted"),
                "appliance_breakdown": _appliances(last),
                "monthly_history": [
                    {"cycle_start": c["intervalStartDateFormatted"], "kwh": c["consumption"], "cost": c.get("cost")}
                    for c in data["cycles"][-24:]
                ],
            }
        acct = data["account"]
        return {
            "total_balance_usd": acct.get("totalBalance"),
            "due_on": ms_to_date(acct["dueOn"]) if acct.get("dueOn") else None,
            "autopay": acct.get("type") == "AUTOPAY_ONLY",
        }
