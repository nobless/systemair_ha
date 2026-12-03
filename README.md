# Systemair Integration for Home Assistant

[![HACS Default](https://img.shields.io/badge/HACS-Default-blue.svg?style=for-the-badge)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/nobless/systemair_ha?style=for-the-badge)](https://github.com/nobless/systemair_ha/releases)
[![GitHub License](https://img.shields.io/github/license/nobless/systemair_ha?style=for-the-badge)](https://github.com/nobless/systemair_ha/blob/main/LICENSE)
[![TIP](https://img.shields.io/badge/buy%20me%20a%20coffee-donate-yellow.svg?style=for-the-badge)](https://dalink.to/an3orik)

This Home Assistant integration allows you to monitor and control **Systemair SAVE** and **Legacy Residential / D24810** ventilation units through supported device profiles. It supports communication via **Modbus TCP**, **Modbus Serial (RS485)**, **Web API**, and experimental **HomeSolution / SAVE CONNECT Cloud** access.

This integration was tested with SAVE VSR 300 and VSR 500 models. Legacy Residential / D24810 support is available through Modbus only.

## Overview

[Systemair SAVE](https://www.systemair.com/en-gb/products/residential-ventilation-systems/air-handling-units/save) units are residential ventilation systems designed for heat recovery. This integration brings your ventilation unit into Home Assistant, allowing you to create advanced automations and gain deep insights into your home's air quality and energy consumption.

## Features

*   **Device Profiles:** Support for `SAVE` and `Legacy Residential / D24810` register maps. Modbus connections can auto-detect the profile or use manual selection.
*   **Multiple Connection Methods:** Support for four different connection types:
    *   **Modbus TCP** - SAVE and Legacy Residential / D24810
    *   **Modbus Serial (RS485)** - SAVE and Legacy Residential / D24810
    *   **Web API (HTTP)** - SAVE via Systemair SAVECONNECT 2.0 IAM module
    *   **HomeSolution / SAVE CONNECT (Cloud)** - SAVE via a Systemair cloud account (**Experimental**)
*   **Climate Control:** Full control over HVAC modes (Off, Fan Only, Heat, Cool), target temperature, fan speed, and preset modes (Auto, Manual, Away, Holiday, etc.).
*   **Heat Recovery Efficiency:** Calculates how much heat the exchanger recovers from the outdoor, supply and extract air temperatures, corrected for the reheater.
*   **Heat Recovery Power:** Heat the exchanger adds to the supply air (W), calculated as supply airflow (m³/h) ÷ 3600 × 1206 J/(m³·K) × (supply − reheater rise − outdoor). It is negative when the rotor cools the incoming air in summer. Created when the model's maximum airflow is known.
*   **Estimated Airflow:** Calculates supply and extract airflow from the live fan output percentage and the selected model's maximum airflow, or from a user-configured installed maximum airflow.
*   **Estimated Power and Energy:** Calculates supply fan, extract fan, and total power consumption from live unit outputs and model specifications, then integrates those power estimates over time for energy tracking in Home Assistant.
*   **Advanced Configuration Controls:** Directly configure key operational parameters from Home Assistant, including:
    *   Temperature Control Mode (Supply air, Room air, etc.)
    *   Fan Regulation Unit (Manual %, RPM, Pressure, etc.)
    *   Defrosting Mode (Soft, Normal, Hard)
    *   Allowing/disallowing manual fan stop.
*   **Enhanced Diagnostic Sensors:** Gain deeper insights into the unit's current state with sensors for:
    *   Indoor Air Quality (IAQ) Level
    *   Active Demand Controller (CO2 or RH)
    *   Current Defrosting State
*   **Sensor Monitoring:** Track key environmental data, including outdoor, supply, and extract air temperatures, as well as relative humidity.
*   **Device Status:** Monitor fan RPM, fan speed percentages, and heater output.
*   **Diagnostics:** Keep an eye on filter lifetime and view detailed alarm statuses. 

## Prerequisites

### Connection Method 1: Modbus TCP (SAVECONNECT 1.0)

1.  A Systemair SAVE or Legacy Residential / D24810 ventilation unit with Modbus TCP access, using **[SAVECONNECT 1.0 (IAM)](https://www.systemair.com/en-gb/p/internet-access-module-iam-110534)** or another Modbus TCP-to-RTU converter.
2.  The module must be connected to the same local network as your Home Assistant instance.
3.  You need to know the IP address of the module. You can typically find this in your router's client list.

### Connection Method 2: Modbus Serial (RS485)

1.  A Systemair SAVE or Legacy Residential / D24810 ventilation unit with accessible Modbus RS485 port.
2.  A **USB-to-Modbus RS485 converter** connected to your Home Assistant server.
3.  The serial port path (e.g., `/dev/ttyUSB0` on Linux, `COM3` on Windows).
4.  Communication parameters (usually 19200 baud, 8 data bits, no parity, 1 stop bit).

### Connection Method 3: Web API (SAVECONNECT 2.0)

1.  A Systemair SAVE ventilation unit equipped with a **[SAVECONNECT 2.0](https://www.systemair.com/en/products/residential-ventilation-systems/accessories/accessories-for-residential-units/control/save-connect)** module.
2.  The IAM module must be connected to the same local network as your Home Assistant instance.
3.  You need to know the IP address of the IAM module. You can typically find this in your router's client list.
4.  The IAM module's web interface should be accessible via HTTP.
5.  If the IAM web interface is password-protected, you need to know the device password.

### Connection Method 4: HomeSolution / SAVE CONNECT (Cloud) — Experimental

1.  A Systemair SAVE ventilation unit linked to your HomeSolution / SAVE CONNECT account.
2.  The email address and password used to sign in to that account.
3.  The ventilation unit and Home Assistant instance must both have internet access.
4.  At least one ventilation unit must be visible in the SAVE CONNECT application or HomeSolution web portal.

> **⚠️ Experimental:** This connection uses Systemair's cloud services and depends on their availability. The entities and controls exposed to Home Assistant may vary according to the capabilities reported for your ventilation unit.

## Installation

Requires Home Assistant 2026.12 or newer.

<!-- ha-marketplace:exclude-start -->
### Marketplace

1.  Go to **Settings > Marketplace**, select **Add from link** in the upper-right corner, and enter `https://github.com/nobless/systemair_ha`.
2.  Open the repository and select **Install**. The setup flow starts right away, without a restart.

The Marketplace replaced HACS in Home Assistant 2026.11. If you installed this integration with HACS before, it carries over and keeps getting updates.

### Manual

1.  Using the tool of choice open the directory (folder) for your [HA configuration](https://www.home-assistant.io/docs/configuration/) (where you find `configuration.yaml`).
2.  If you do not have a `custom_components` directory (folder) there, you need to create it.
3.  In the `custom_components` directory (folder) create a new folder called `systemair`.
4.  Download all files from the `custom_components/systemair/` directory (folder) in this repository.
5.  Place the files you downloaded in the new directory (folder) you created.
6.  Restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Configuration

Configuration is done entirely through the Home Assistant user interface.

1.  Navigate to **Settings > Devices & Services**.
2.  Click the **+ Add Integration** button in the bottom right corner.
3.  Search for "**Systemair**" and select it.
4.  Select your **connection type**:

### Option A: Modbus TCP

Configure connection to SAVECONNECT 1.0 or compatible Modbus TCP module:

*   **Host:** The IP address of your Systemair module (e.g., `192.168.1.50`).
*   **Port:** The Modbus TCP port for the module. The default is `502`.
*   **Slave ID:** The Modbus slave ID of the unit. The default is `1`.
*   **Device Profile:** Select `Auto`, `SAVE`, or `Legacy Residential / D24810`. Auto-detection is available for Modbus only.
*   **Ventilation Unit Model:** Select your specific unit model from the dropdown list. For SAVE units, this is used for power consumption calculations.

### Option B: Modbus Serial (RS485)

Configure connection via USB-to-Modbus RS485 converter:

*   **Serial Port:** The serial port path (e.g., `/dev/ttyUSB0` on Linux, `COM3` on Windows).
*   **Baud Rate:** Communication speed. Default is `19200`.
*   **Data Bits:** Number of data bits. Options: `7` or `8` (default: `8`).
*   **Parity:** Parity checking. Options: `N` (None), `E` (Even), `O` (Odd). Default is `N`.
*   **Stop Bits:** Number of stop bits. Options: `1` or `2` (default: `1`).
*   **Slave ID:** The Modbus slave ID of the unit. The default is `1`.
*   **Device Profile:** Select `Auto`, `SAVE`, or `Legacy Residential / D24810`. Auto-detection is available for Modbus only.
*   **Ventilation Unit Model:** Select your specific unit model from the dropdown list.

### Option C: Web API (SAVECONNECT 2.0)

Configure connection to SAVECONNECT 2.0 IAM module:

*   **IP Address:** The IP address of your SAVECONNECT 2.0 IAM module (e.g., `192.168.1.50`).
*   **Device Password (Optional):** Enter the password used by the SAVECONNECT 2.0 IAM web interface if one is configured.
*   **Ventilation Unit Model (Optional):** You can manually select your unit model, or leave it empty to auto-detect from the device.

Web API uses the `SAVE` profile only.

### Option D: HomeSolution / SAVE CONNECT (Cloud) — Experimental

Configure the integration using the same account as the SAVE CONNECT application or HomeSolution web portal. A local IP address is not required:

*   **Email:** The email address associated with your HomeSolution / SAVE CONNECT account.
*   **Password:** The password for your HomeSolution / SAVE CONNECT account.
*   **Ventilation Unit:** Select the unit to add from the devices available in your account.
*   **Ventilation Unit Model:** Select the model of the chosen unit. This is used for airflow and power consumption calculations.

HomeSolution uses the `SAVE` profile only.

> **⚠️ Experimental:** This connection depends on Systemair's cloud service and requires internet access. Entity availability may differ from local Modbus or Web API connections because only capabilities exposed by the cloud service can be used.

---

5.  Click **Submit**. The integration will test the connection and add the Systemair device and its entities to Home Assistant.

You can change the model at any time after installation by navigating to the integration's page and clicking **Configure**.

## Integration Options

After installation, configure these options via **Settings > Devices & Services > Systemair > Configure**:

| Option | Range | Default | Description |
|--------|-------|---------|-------------|
| Ventilation Unit Model | — | VSR 300 | Select your unit model; used for SAVE airflow, power, and energy calculations |
| Installed Maximum Supply Airflow | 1-5000 m³/h | Model specification | Optional measured or commissioned maximum supply airflow used to improve the airflow estimate |
| Installed Maximum Extract Airflow | 1-5000 m³/h | Model specification | Optional measured or commissioned maximum extract airflow used to improve the airflow estimate |
| Update Interval | 10-120s | 60s | How often to poll the device for updates |
| Max Registers per Web API Request | 30-125 | 70 | Registers per request (Web API only) |
| Enable Alarm History | True/False | False | Enable fetching alarm history (increases Modbus load) |

> **⚠️ Note:** Some units (e.g., VTR 300) may experience Modbus communication hangs with low update intervals. If you experience connectivity issues, or see repeated `MB DISCONNECTED` warnings with the Web API, increase the update interval (e.g. 60 s) or lower **Max Registers per Web API Request** (e.g. to 40). Short Web API outages (up to 3 failed polls) keep the last known values instead of making entities unavailable. Lowering the update interval below default is at your own risk.

## Changing the connection

To change the IP address, port, Modbus device address, framing, serial port settings or the Web API password, open **Settings > Devices & Services > Systemair**, select the three dots menu of the entry, and choose **Reconfigure**. The unit is tested with the new settings before they are saved. A Web API entry only accepts an address that belongs to the same IAM.

Web API entries also follow the IAM when its IP address changes: Home Assistant sees the IAM's MAC address on the network and updates the entry by itself. The MAC also links the Systemair device to the device your router integration (for example UniFi or FRITZ!Box) keeps for the same IAM.

## Linking an IAM to a Modbus entry

If your unit is connected over Modbus but also has an IAM (SAVECONNECT) module on the network, for example just for the mobile app, you can link it to the Modbus entry. Fill in **IAM address** (the IAM's IP address or host name) when you add or reconfigure a Modbus TCP or RS485 entry, and the integration reads the IAM's MAC address from it. If the IAM isn't reachable from Home Assistant, type its **IAM MAC address** instead. Both fields are optional.

The MAC links the Systemair device to the device your router integration keeps for the same IAM, and the IAM address becomes the device's **Visit** link. When the IAM gets a new IP address, Home Assistant sees it on the network and updates the stored address by itself. Data still comes over Modbus; the IAM is never polled.

## Shared Modbus connections

Modbus TCP and RS485 connections go through Home Assistant's built-in Modbus integration. If another integration talks to the same gateway or RS485 port (for example an energy meter on the same bus), both share one connection and their requests take turns instead of fighting over the bus. You can see every connection and who uses it under **Settings > Connectivity > Modbus**.

Both integrations must use the same connection settings (framing, baud rate and so on) for a shared gateway or port. If they don't, the Systemair entry fails to set up and says which device is in use.

## Troubleshooting

- **Diagnostics:** select **Download diagnostics** in the entry's three dots menu and attach the file to your issue. Addresses, passwords, the MAC address and the serial number are removed from it.
- **Repairs:** when a SAVE unit reports a different model than the one you configured, a repair under **Settings > System > Repairs** says so. Airflow, power and energy estimates use the configured model, so change it in the options if the unit is right.
- **Unreachable unit:** when the unit or gateway can't be reached, the integration logs it once at info level and again when it's back, instead of an error on every poll.
- **Debug logging:** select **Enable debug logging** in the entry's three dots menu, reproduce the problem, then select **Disable debug logging** to download the log. It shows the connection settings used at setup, every register read and write with its address and value, which registers changed on each poll (with their SAVE names), retries and timeouts, Web API requests and replies, HomeSolution cloud refreshes, and what was entered in the setup and options dialogs. Passwords and the HomeSolution e-mail address are never logged, but the log does contain IP and MAC addresses, so check it before posting it publicly.

## Entities Provided

This integration creates a single device for your ventilation unit with the following entities:

Entity availability depends on the selected device profile. The `SAVE` profile exposes the full entity set. The `Legacy Residential / D24810` profile exposes the subset supported by the D24810 register map.

#### Climate

The primary entity for controlling the unit.

*   **HVAC Modes:** `Off`, `Fan Only`, `Heat`, `Cool`, `Heat/Cool`.
*   **Fan Modes:** `Low`, `Medium`, `High`.
*   **Preset Modes:** `Auto`, `Manual`, `Crowded`, `Refresh`, `Fireplace`, `Away`, `Holiday`.
*   **Controls:** Target Temperature, Current Temperature, Current Humidity.

#### Model identification

Over Modbus TCP and Serial, SAVE units are asked for the model name they store in holding registers 8021–8030. When the unit reports one, it appears as the model ID on the device page and in the integration options, and a warning is logged if it doesn't match the model you selected. Airflow and power estimates keep using the selected model, because the reported name doesn't include variants such as L/R or heater size.

#### Sensors

*   **Temperatures:** Outside Air, Supply Air, Extract Air, Overheat Sensor.
*   **Humidity:** Extract Air Relative Humidity.
*   **Fan Speeds:** Supply & Extract Air Fan RPM, Supply & Extract Air Fan Regulated Speed (%).
*   **Heater:** Heater Output Value (%).
*   **Heat Recovery Efficiency:** Heat exchanger temperature efficiency (%), calculated as (supply − outdoor) / (extract − outdoor). The unit has no efficiency register, and the "Efficiency temperature sensor (EFT)" entity is only the raw reading of an optional accessory sensor. Because the supply air sensor sits after the reheater, the heater's estimated temperature rise (heater power ÷ supply airflow) is subtracted first. The sensor is unavailable when the extract/outdoor difference is under 5 K, when the heater is running and its rise can't be estimated, or when the result is implausible. Attributes show the reheater correction and the heat exchanger output, since a throttled rotor lowers the measured value on purpose.
*   **Estimated Airflow:** Supply and Extract Airflow (m³/h), calculated as the live fan output percentage multiplied by the selected model's maximum airflow. A separately measured or commissioned maximum can be configured for each side.
*   **Estimated Power:** Supply Fan, Extract Fan, Heater, and Total Power (W), calculated from the selected model's fan and heater specifications together with live fan and heater output values. Heater power is the model's rated electric heater power multiplied by the heater TRIAC output (%), and is only created for models with an electric heater.
*   **Estimated Energy:** Supply Fan, Extract Fan, Heater, and Total Energy (kWh), accumulated by integrating the corresponding estimated power values over time. These are `total_increasing` energy sensors, so they can be added to the Energy dashboard (for example Heater Energy as an individual device).
*   **Diagnostics:** Indoor Air Quality, Active Demand Controller, Defrosting State.
*   **Filter:** Filter Remaining Time (in seconds) and the date the filter was last replaced.
*   **Timed modes:** Time left in the active Away, Holiday, Fireplace, Refresh or Crowded mode.
*   **Free Cooling:** Free cooling state (Disabled, Enabled, Daytime, Temperatures not reliable) and the heater block countdown after free cooling.
*   **Alarms:** Individual sensors for each possible alarm (e.g., Frost Protection, Filter Alarm) showing its current state.

> **⚠️ Estimated values:** Airflow, power, and energy sensors are calculated estimates; they are not direct readings from airflow instruments or electricity meters. Their accuracy depends on the selected model, available live output signals, model specifications, duct-system resistance, filter condition, and installation balancing. Configure measured maximum supply and extract airflow values when available to improve airflow estimates. Do not use these sensors for billing, safety-critical decisions, or professional system commissioning.

#### Binary Sensors

*   **Heat Exchange Active:** `on` when the heat exchanger is running.
*   **Heater Active:** `on` when the heating element is active.
*   **Free Cooling Temperatures Reliable:** `on` when the unit trusts its temperature readings enough to run free cooling.

#### Switches

*   **Eco Mode:** A switch to enable or disable the energy-saving Eco mode.
*   **Free Cooling:** A switch to enable or disable the free cooling function.
*   **Allow Manual Fan Stop:** A configuration switch to permit the fans to be turned completely off.

#### Fan

*   **Ventilation:** On/off, speed as a percentage (Low 33 %, Normal 66 %, High 100 %), and the same user modes as the climate entity as presets. Turning it off needs **Allow Manual Fan Stop** enabled.

#### Numbers

*   **Time Delays:** Entities to configure the duration for timed preset modes like `Holiday`, `Away`, and `Fireplace`.
*   **Circulation pumps** (disabled by default): start temperatures and stop delays for heating, cooling, changeover and extra controller pumps. Matching pump status and countdown sensors are also disabled by default. Enable them only if your unit has water coils; units with an electric heater (e.g. VTR 250/B) have no pumps.
*   **Outdoor Air Compensation** (disabled by default): start and stop temperatures and the maximum fan speed decrease for winter and summer.
*   **Moisture Transfer Setpoint** (disabled by default): target for the rotor's moisture transfer control.

#### Selects

*   **Temperature Control Mode:** Choose the sensor used for temperature regulation (Supply air, Room air, Extract air).
*   **Fan Regulation Unit:** Select the fan control method (Manual %, RPM, Pressure, etc.).
*   **Defrosting Mode:** Configure the aggressiveness of the defrosting cycle (Soft, Normal, Hard).

## Automation Blueprints

Ready-made automation blueprints for the Ventilation fan entity are in [`blueprints/automation/systemair/`](blueprints/automation/systemair). Click an **Import** button below, or copy the YAML file to `<config>/blueprints/automation/systemair/`, then create an automation from **Settings → Automations & Scenes → Blueprints**.

| Blueprint | What it does | Import |
| --- | --- | --- |
| [Bathroom humidity boost](blueprints/automation/systemair/bathroom_boost.yaml) | Fan to High while a humidity sensor is above a threshold, then back to the previous mode (Auto, or Manual at the old speed). | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/bathroom_boost.yaml) |
| [Fireplace / boost on demand](blueprints/automation/systemair/fireplace_boost.yaml) | Start Fireplace or Refresh from a switch, button or helper. The unit ends the mode itself after its time delay; optionally end early when the switch turns off. | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/fireplace_boost.yaml) |
| [Away and back](blueprints/automation/systemair/away_and_back.yaml) | Away when everyone has left, Auto when someone returns, optional Crowded while a guest helper is on. | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/away_and_back.yaml) |
| [Filter reminder](blueprints/automation/systemair/filter_reminder.yaml) | Notify when the filter has N days left (default 14) and weekly while overdue. | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/filter_reminder.yaml) |
| [Alarm notification](blueprints/automation/systemair/alarm_notification.yaml) | Notify when an alarm sensor (or the Active alarms counter) raises and, optionally, clears. | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/alarm_notification.yaml) |
| [Night quiet mode](blueprints/automation/systemair/night_quiet.yaml) | Fixed Low/Normal speed during a night window, back to Auto in the morning. | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/night_quiet.yaml) |
| [Poor outdoor air](blueprints/automation/systemair/poor_outdoor_air.yaml) | Run at Low or stop the fans while an outdoor air-quality sensor is above a threshold, then back to Auto. | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/poor_outdoor_air.yaml) |
| [Refresh air before bedtime](blueprints/automation/systemair/refresh_before_sleep.yaml) | Start Refresh mode at a set time before bedtime; the unit ends it after its time delay. | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/refresh_before_sleep.yaml) |
| [Low power mode when electricity is expensive](blueprints/automation/systemair/low_power_mode.yaml) | When a price sensor is high: ECO on, lowest fan speed, ECO offset raised. Restores the previous settings when the price drops. | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/low_power_mode.yaml) |
| [Fireplace boost with custom levels](blueprints/automation/systemair/fireplace_levels_boost.yaml) | While a switch is on, Fireplace mode runs with a higher supply and lower extract level, then the old Fireplace levels and mode are restored. Enable the Fireplace supply and extract selects first. | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/nobless/systemair_ha/blob/main/blueprints/automation/systemair/fireplace_levels_boost.yaml) |

Notes:

- The blueprints use the Ventilation fan's user modes (`fan.set_preset_mode`) and speeds (`fan.set_percentage`: 33 % Low, 66 % Normal, 100 % High). Setting a speed switches the unit to Manual first, so no extra step is needed. Away, Holiday and Fireplace are not interrupted unless a blueprint is about those modes.
- Returning "to the previous mode" is kept in the running automation. A Home Assistant restart in the middle of a boost leaves the fan where it was; set Auto manually in that case.
- The Cooker Hood mode cannot be requested over Modbus (the unit only accepts Auto, Manual, Crowded, Refresh, Fireplace, Away, Holiday), so there is no blueprint for it. Use a cooker-hood contact on the unit's digital input.
- Stopping the fans (poor outdoor air, 0 %) needs **Allow manual fan stop** on the unit.
- Tests check that each blueprint matches Home Assistant's blueprint and automation schemas, that all templates compile and that the decision logic renders correctly. They have **not** been run against real hardware or a live Home Assistant automation engine.

## Lovelace Cards

### Airflow diagram card (built in)

The integration ships a dashboard card that draws the unit with its four air paths (outdoor, exhaust, extract, supply) and fills it with live values: temperatures and the temperature setpoint, extract humidity, fan output and airflow, rotor efficiency and output, reheater output (a glowing coil with an output bar), recovered heat, total power, filter days left, ECO offset, and the current mode. The filters get a yellow outline and "!" badge within 14 days of a change or on a filter warning, and a red one when the filter time is up or the filter alarm is active, showing how many days late the change is (from Filter Last Replaced and Filter Period). The gear icon at the top right opens the unit's device page with all its settings. Click a value to open its entity.

![Airflow diagram card](docs/images/airflow-card.png)

No download or dashboard resource is needed: the card is loaded automatically once the integration is set up (reload the browser after updating). Add it from the card picker ("Systemair airflow") or with YAML:

```yaml
type: custom:systemair-airflow-card
```

Options, all optional:

| Option | Description |
| --- | --- |
| `title` | Heading above the diagram. |
| `device_id` | The Systemair device to show, when you have more than one. Defaults to the first one. |
| `entities` | Overrides for single values, for example `exhaust_temperature: sensor.my_exhaust_sensor`. Keys: `outdoor_temperature`, `supply_temperature`, `extract_temperature`, `exhaust_temperature`, `extract_humidity`, `supply_fan`, `extract_fan`, `supply_airflow`, `extract_airflow`, `recovery_efficiency`, `rotor_output`, `recovered_power`, `total_power`, `heater_output`, `heater_active`, `eco_active`, `eco_offset`, `filter_remaining`, `filter_replaced`, `filter_period`, `filter_alarm`, `filter_warning`, `control_mode`, `climate`. |

The exhaust temperature comes from the optional EFT accessory sensor when it is fitted and its "Efficiency temperature sensor (EFT)" entity is enabled. Units without the sensor report 0.0 °C on that input, so the EFT entity shows unknown when it reads 0.0 °C while outdoor and extract air are both above 1 °C, and the card ignores any exhaust reading outside the outdoor-to-extract range. Without it, the temperature is estimated from the extract temperature and the recovered heat, and shown with "≈". The temperature setpoint is shown above the air the unit controls, as set by the Temperature Control Mode: supply air, or extract air ("Set") and room air ("Room set") above the extract column.

### Systemair Lovelace Cards

To get the best experience, it is recommended to also install the [Systemair Lovelace Cards](https://github.com/AN3Orik/systemair-lovelace) pack, which provides specific way to display some information from integration (example: alarm history).

1.  Open HACS and go to "Custom integrations". Enter the URL `https://github.com/AN3Orik/systemair-lovelace`, choose type Dashboard and click Add.
2.  Find the "Systemair Lovelace Cards" in the list and click **Download**.
3.  Follow the instructions to add the card to your dashboard.

> **⚠️ Important:** To use the **Alarm History** feature in these cards, you must enable the `Enable Alarm History` option in the integration configuration. Be aware that enabling this option will significantly increase the data read from Modbus (adds ~250 registers per poll) and may cause slowdowns or timeouts on some units.
