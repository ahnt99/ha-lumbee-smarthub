# Lumbee River EMC SmartHub — Home Assistant integration

Custom Home Assistant integration for **Lumbee River Electric Cooperative SmartHub**
(`lumbeeriver.smarthub.coop`). It logs in with your SmartHub username/password, pulls your
account + billing data on a configurable schedule, and exposes usage sensors with rich
attributes — including **per-appliance (disaggregated) breakdown** ready for
[ApexCharts](https://github.com/RomRider/apexcharts-card) cards.

No add-ons, no MQTT, no cron — it's a plain integration with a config flow.

## Features

- **Config-flow setup** — you enter SmartHub login/email + password when adding the integration
- **Configurable polling interval** — via *Configure* on the integration options (hours)
- **Re-auth**: if SmartHub rejects your credentials, the entry asks for a new password (no re-add)
- Brand icon/logo included (`brand/` folder) — shows up in Settings → Devices & Services
- Appliance-level breakdown for the last bill (EV charging, HVAC, water heating, …) straight from
  the SmartHub usage dashboard (Bidgely), no scraping

## Entities

One service device (*Lumbee River EMC (SmartHub)*) with three sensors:

| Entity | Unit | Description |
|---|---|---|
| `sensor.*_current_cycle_usage` | kWh | Energy used so far in the open billing cycle |
| `sensor.*_last_bill_usage` | kWh | Energy of the most recent closed bill |
| `sensor.*_amount_due` | $ | Current amount due |

### Attributes

**Current cycle usage**

| Attribute | Description |
|---|---|
| `cost_so_far_usd` / `projected_bill_usd` | current cost / projected bill |
| `projected_kwh`, `days_left_in_cycle` | projection details |
| `cycle_start` / `cycle_end` | billing cycle dates |
| `average_bill_usd` / `average_kwh` | your 12-month average |
| `daily_usage` | last **60 days** as `[{date, kwh, cost}, …]` |
| `appliance_breakdown` | see below |

**Last bill usage**

| Attribute | Description |
|---|---|
| `bill_cost_usd`, `cycle_start`, `cycle_end` | last bill summary |
| `monthly_history` | last **24 bills** as `[{cycle_start, kwh, cost}, …]` |
| `appliance_breakdown` | see below |

**Amount due**

| Attribute | Description |
|---|---|
| `total_balance_usd`, `due_on`, `autopay` | account summary |

**`appliance_breakdown`** — a dict keyed by Bidgely category:

```json
{
  "electricVehicle": {"kwh": 390.0, "cost": 47.0, "pct": 29.0},
  "alwaysOn":        {"kwh": 383.0, "cost": 46.0, "pct": 28.0},
  "spaceHeating":    {"kwh": 101.0, "cost": 12.0, "pct": 7.0}
}
```

Common keys: `electricVehicle`, `alwaysOn`, `spaceHeating`, `airConditioning`,
`waterHeating`, `cooking`, `laundry`, `entertainment`, `refrigeration`, `lighting`, `other`.

## Install

### Via the Marketplace (Recommended)

Starting with Home Assistant 2026.11, HACS is built into Home Assistant as the **Marketplace** (found under **Settings → Marketplace**). This repository is not in the default catalog yet, so add it as a custom repository (a GitHub connection is required for this step):

1. Go to **Settings → Marketplace**
2. In the upper-right corner, select **Add from link**
3. Under **GitHub link**, enter:
   ```
   https://github.com/ahnt99/ha-lumbee-smarthub
   ```
4. Select **Add** (choose type **Integration** if prompted)
5. Open **SmartHub (Lumbee River EMC)** in the list and click **Install**
6. The setup flow opens automatically — enter your SmartHub login (email) and password. If you close it, add it under **Settings → Devices & Services**
7. Optionally click **Configure** on the integration to change how often data is pulled

> **On Home Assistant 2026.10 or older:** use HACS as before — **Integrations → ⋮ → Custom repositories**, add the URL above with category **Integration**, then **Download** and restart.

### Manual Installation

1. Copy `custom_components/smarthub/` into your Home Assistant `config/custom_components/` folder.
2. Restart Home Assistant.
3. **Settings → Devices & Services → Add Integration → “SmartHub (Lumbee River EMC)”**.
4. Enter your SmartHub login (email) and password.
5. Optionally click **Configure** on the integration to change how often data is pulled.

## ApexCharts examples

### Appliance donut (kWh with cost per slice)

> **apexcharts-card 2.x tips:** in `sections`-layout views add `section_mode: true` or slices
> render missing; pie/donut want **one series per slice** whose `data_generator` returns
> `[[label, value]]`; the legend composes `name + value + unit`, so bake extra text (like the
> dollar amount) into `unit` — and avoid string-function formatters (they hang the card).

```yaml
type: custom:apexcharts-card
chart_type: donut
section_mode: true
header:
  show: true
  title: Appliance breakdown (last bill)
  show_states: false
series:
  - entity: sensor.lumbee_river_emc_smarthub_last_bill_usage
    name: EV Charging
    color: "#2569c2"
    unit: kWh ($47)
    data_generator: >
      return (() => {const ab = hass.states['sensor.lumbee_river_emc_smarthub_last_bill_usage'].attributes.appliance_breakdown || {};return ab['electricVehicle'] ? [['EV Charging', ab['electricVehicle']['kwh']]] : [];})()
  # …repeat per category, adjusting name/color/unit/data_generator key…
apex_config:
  chart:
    height: 360
  legend:
    position: right
    fontSize: 12px
  plotOptions:
    pie:
      donut:
        width: 60%
      customScale: 1.05
grid_options:
  columns: full
```

### Daily usage (last 60 days)

Columns from `daily_usage`, a **live average line** computed in JS from the same
attribute, and grey `Most / Least / Avg` labels via annotations:

```yaml
type: custom:apexcharts-card
section_mode: true
graph_span: 60days
header:
  show: true
  title: Daily usage
  show_states: false
series:
  - entity: sensor.lumbee_river_emc_smarthub_current_cycle_usage
    type: column
    name: Daily usage
    color: "#f0d24f"
    unit: kWh
    data_generator: >
      return (() => {const du = hass.states['sensor.lumbee_river_emc_smarthub_current_cycle_usage'].attributes.daily_usage || [];return du.map(d => [new Date(d.date + 'T00:00:00').getTime(), d.kwh]);})()
  - entity: sensor.lumbee_river_emc_smarthub_current_cycle_usage
    name: Average
    type: line
    color: "#b0b0b0"
    stroke_width: 2
    unit: kWh/day
    data_generator: >
      return (() => {const st = hass.states['sensor.lumbee_river_emc_smarthub_current_cycle_usage'];const du = (st && st.attributes['daily_usage']) || [];if (!du.length) return [];const avg = du.reduce((a,b)=>a+b['kwh'],0)/du.length;const t0 = new Date(du[0]['date']+'T00:00:00').getTime();const t1 = new Date(du[du.length-1]['date']+'T00:00:00').getTime()+86400000;return [[t0, avg],[t1, avg]];})()
apex_config:
  chart:
    height: 240
  legend:
    show: false
  annotations:
    points:
      # static labels — regenerate when data changes (see dashboard/energy-view.yaml
      # for fully-populated examples; x is epoch ms, y is kWh)
      - x: 1795928400000
        y: 104.2
        label:
          text: "Most: 104.2 kWh · Nov 29"
          style:
            background: "#616161"
            color: "#ffffff"
  xaxis:
    type: datetime
grid_options:
  columns: full
```

The 24-month bill chart is the same pattern driven by the
`…last_bill_usage.attributes.monthly_history` attribute (key `cycle_start`) —
the exact config is in [`dashboard/energy-view.yaml`](dashboard/energy-view.yaml).

> **apexcharts-card 2.x gotchas:** every series must reference an `entity` even when
> `data_generator` supplies the data; there is no `stats:` section any more; label/legend
> `formatter` strings are never compiled (they break the card) — so any *text* labels must
> be static, while lines/bars computed in `data_generator` stay live.

## Complete dashboard example

[`dashboard/energy-view.yaml`](dashboard/energy-view.yaml) is the full **Energy**
sections-view shown above, ready to paste into a raw Lovelace config (or copy
individual cards from). It needs:

- [Mushroom](https://github.com/piitaya/lovelace-mushroom) cards (bill/usage tiles)
- [ApexCharts card](https://github.com/RomRider/apexcharts-card) (breakdown donut,
  60-day and 24-month bars with live average lines)
- [Card Mod](https://github.com/thomasloven/lovelace-card-mod) (live usage/bill statistics footers)

Note: the grey `Most / Least / Avg` annotation labels are static text — they show
the values at export time. Update them when your data changes or delete the
`annotations` blocks; everything else (bars, donut slices, average lines, tiles)
is computed live from the sensor attributes.

## How it works

Plain HTTP against the endpoints the SmartHub web app itself uses:

1. `POST /services/oauth/auth/v2` (form login, `X-XSRF-TOKEN` from the cookie) → account token
2. `GET /services/secured/bidgely-customer-identification/init-payload` → session bootstrap for the
   embedded usage widget (Bidgely)
3. `POST https://nisc-prodapi.bidgely.com/v2.0/web/wc-session` → widget user id + bearer token
4. Usage data via Bidgely `usage-chart-details` (`mode=year` = bills, `mode=month` = days **per
   billing cycle** — the integration stitches cycles back-to-back for the 60-day series) and
   `billprojections`, plus SmartHub `customer-overview` for balances

Everything is stdlib + aiohttp; no credentials are stored anywhere besides the config entry.

## Notes & limitations

- Password is stored in the config entry (`.storage/core.config_entries`), not in code.
- `appliance_breakdown`, daily and history data reflect the **last closed bill** — the utility
  publishes it on bill close, so appliance figures refresh with each cycle.
- The 60-day `daily_usage` needs 2–3 extra API calls per refresh (per-cycle stitching); that's normal.
- Works with the SmartHub "RIVR" UI (version 26.x). Older SmartHub themes may need endpoint tweaks.

## License

MIT
