/**
 * Systemair airflow card.
 *
 * A schematic of a Systemair SAVE unit with its four air paths (outdoor,
 * exhaust, extract, supply), fans, rotary heat exchanger and reheater, filled
 * with live values from the Systemair integration. Served by the integration
 * itself, so no extra resource has to be added to the dashboard.
 *
 *   type: custom:systemair-airflow-card
 *   device_id: <optional, the first Systemair unit by default>
 *   title: <optional>
 *   entities:            # optional per-value overrides
 *     exhaust_temperature: sensor.my_exhaust_sensor
 */

const CARD_TYPE = "systemair-airflow-card";
const PLATFORM = "systemair";

// Card value -> [entity domain, integration translation key].
const ENTITY_KEYS = {
  outdoor_temperature: ["sensor", "outside_air_temperature"],
  supply_temperature: ["sensor", "supply_air_temperature"],
  extract_temperature: ["sensor", "extract_air_temperature"],
  // The optional EFT accessory sensor sits in the exhaust air after the rotor.
  exhaust_temperature: ["sensor", "efficiency_temperature_sensor_eft"],
  extract_humidity: ["sensor", "extract_air_relative_humidity"],
  supply_fan: ["sensor", "meter_saf_reg_speed"],
  extract_fan: ["sensor", "meter_eaf_reg_speed"],
  supply_airflow: ["sensor", "supply_airflow"],
  extract_airflow: ["sensor", "extract_airflow"],
  recovery_efficiency: ["sensor", "heat_recovery_efficiency"],
  rotor_output: ["sensor", "heat_exchanger_output"],
  recovered_power: ["sensor", "heat_recovery_power"],
  total_power: ["sensor", "total_power"],
  heater_output: ["sensor", "heater_output_value"],
  heater_active: ["binary_sensor", "heater_active"],
  filter_remaining: ["sensor", "filter_remaining_time"],
  filter_replaced: ["sensor", "filter_last_replaced"],
  filter_period: ["number", "filter_period"],
  filter_alarm: ["sensor", "alarm_reg_alarm_filter_alarm"],
  filter_warning: ["sensor", "alarm_reg_alarm_filter_warning_alarm"],
  eco_active: ["binary_sensor", "eco_function_active"],
  eco_offset: ["number", "eco_mode_temperature_offset"],
  control_mode: ["select", "temperature_control_mode"],
  climate: ["climate", "saveconnect"],
};

const PRESET_LABELS = {
  auto: "Auto",
  manual: "Manual",
  crowded: "Crowded",
  refresh: "Refresh",
  fireplace: "Fireplace",
  away: "Away",
  holiday: "Holiday",
  cooker_hood: "Cooker hood",
  vacuum_cleaner: "Vacuum cleaner",
  cdi1: "CDI 1",
  cdi2: "CDI 2",
  cdi3: "CDI 3",
  pressure_guard: "Pressure guard",
};

// Systemair calls the middle airflow level "Normal".
const FAN_LABELS = { off: "Off", low: "Low", medium: "Normal", high: "High" };

// Volumetric heat capacity of air, J/(m³·K), divided by 3600 s/h.
const AIR_W_PER_M3H_K = 1206 / 3600;

const SVG = `
<svg class="diagram" viewBox="0 -16 400 446" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Ventilation unit airflow diagram">
  <defs>
    <linearGradient id="rotorFill" x1="0" x2="1" y1="0" y2="0">
      <stop offset="0" stop-color="var(--sa-cold)"/>
      <stop offset="1" stop-color="var(--sa-warm)"/>
    </linearGradient>
    <marker id="arrowHead" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="4" markerHeight="4" orient="auto-start-reverse">
      <path d="M0 0 L10 5 L0 10 z" fill="context-stroke"/>
    </marker>
  </defs>

  <!-- Column headings -->
  <g class="heading" text-anchor="middle">
    <text x="40" y="20" fill="var(--sa-cold)">Outdoor</text>
    <text x="115" y="20" fill="var(--sa-exhaust)">Exhaust</text>
    <text x="290" y="20" fill="var(--sa-warm)">Extract</text>
    <text x="360" y="20" fill="var(--sa-supply)">Supply</text>
  </g>

  <!-- Temperatures -->
  <g class="temp" text-anchor="middle">
    <text id="outdoor_temperature" x="40" y="44">–</text>
    <text id="exhaust_temperature" x="115" y="44">–</text>
    <text id="extract_temperature" x="290" y="44">–</text>
    <text id="supply_temperature" x="360" y="44">–</text>
  </g>
  <text id="setpoint" class="setpoint" x="360" y="59" text-anchor="middle"></text>

  <!-- Direction chevrons -->
  <g fill="none" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round">
    <path d="M32 64 L40 71 L48 64" stroke="var(--sa-cold)" opacity="0.45"/>
    <path d="M32 74 L40 81 L48 74" stroke="var(--sa-cold)"/>
    <path d="M107 81 L115 74 L123 81" stroke="var(--sa-exhaust)" opacity="0.45"/>
    <path d="M107 71 L115 64 L123 71" stroke="var(--sa-exhaust)"/>
    <path d="M282 64 L290 71 L298 64" stroke="var(--sa-warm)" opacity="0.45"/>
    <path d="M282 74 L290 81 L298 74" stroke="var(--sa-warm)"/>
    <path d="M352 81 L360 74 L368 81" stroke="var(--sa-supply)" opacity="0.45"/>
    <path d="M352 71 L360 64 L368 71" stroke="var(--sa-supply)"/>
  </g>

  <!-- Ducts, each drawn in the direction the air moves -->
  <g fill="none" stroke-width="14" stroke-linejoin="round">
    <path d="M40 94 V330 H150" stroke="var(--sa-cold)"/>
    <path d="M150 250 H115 V94" stroke="var(--sa-exhaust)"/>
    <path d="M290 94 V250 H250" stroke="var(--sa-warm)"/>
    <path d="M250 330 H360 V94" stroke="var(--sa-warm)"/>
  </g>
  <!-- Duct mouths -->
  <g class="mouth">
    <rect x="28" y="89" width="24" height="8" rx="4" fill="var(--sa-cold)"/>
    <rect x="103" y="89" width="24" height="8" rx="4" fill="var(--sa-exhaust)"/>
    <rect x="278" y="89" width="24" height="8" rx="4" fill="var(--sa-warm)"/>
    <rect x="348" y="89" width="24" height="8" rx="4" fill="var(--sa-warm)"/>
  </g>
  <g class="flow" fill="none" stroke-width="3" stroke-linecap="round">
    <path id="flow_outdoor" d="M40 94 V330 H150"/>
    <path id="flow_exhaust" d="M150 250 H115 V94"/>
    <path id="flow_extract" d="M290 94 V250 H250"/>
    <path id="flow_supply" d="M250 330 H360 V94"/>
  </g>

  <!-- Filters -->
  <g class="filter" id="filters" data-key="filter_remaining">
    <g class="filter-unit">
      <rect class="filter-body" x="16" y="134" width="48" height="34" rx="7"/>
      <text class="filter-label" x="40" y="144" text-anchor="middle">FILTER</text>
      <g class="badge"><circle cx="62" cy="136" r="7"/><text x="62" y="139.5" text-anchor="middle">!</text></g>
      <path class="pleats" d="M22 162 L26 149 L30 162 L34 149 L38 162 L42 149 L46 162 L50 149 L54 162 L58 149"/>
    </g>
    <g class="filter-unit">
      <rect class="filter-body" x="266" y="104" width="48" height="34" rx="7"/>
      <text class="filter-label" x="290" y="114" text-anchor="middle">FILTER</text>
      <g class="badge"><circle cx="312" cy="106" r="7"/><text x="312" y="109.5" text-anchor="middle">!</text></g>
      <path class="pleats" d="M272 132 L276 119 L280 132 L284 119 L288 132 L292 119 L296 132 L300 119 L304 132 L308 119"/>
    </g>
  </g>

  <!-- Extract humidity -->
  <text id="extract_humidity" class="value" x="278" y="200" text-anchor="end">–</text>

  <!-- Exhaust (extract air) fan -->
  <g class="fan" data-key="extract_fan">
    <circle cx="115" cy="160" r="21"/>
    <text id="extract_fan" x="115" y="165" text-anchor="middle">–</text>
  </g>
  <text id="extract_airflow" class="value small" x="140" y="196" text-anchor="start">–</text>

  <!-- Supply fan -->
  <g class="fan" data-key="supply_fan">
    <circle cx="360" cy="280" r="21"/>
    <text id="supply_fan" x="360" y="285" text-anchor="middle">–</text>
  </g>
  <text id="supply_airflow" class="value small" x="334" y="284" text-anchor="end">–</text>

  <!-- Filter time left, bottom left -->
  <g data-key="filter_remaining">
    <text class="label" x="12" y="400" text-anchor="start">Filter</text>
    <text id="filter_remaining" class="value small" x="12" y="416" text-anchor="start">–</text>
  </g>

  <!-- Reheater: a heating coil that glows with its output -->
  <g class="heater" id="heater" data-key="heater_output">
    <rect class="heater-body" x="333" y="138" width="54" height="72" rx="9"/>
    <text class="heater-label" x="360" y="152" text-anchor="middle">HEATER</text>
    <path class="coil" d="M341 166 q4.75 -9 9.5 0 t9.5 0 t9.5 0 t9.5 0"/>
    <text id="heater_output" x="360" y="190" text-anchor="middle">–</text>
    <rect class="heater-track" x="341" y="198" width="38" height="4" rx="2"/>
    <rect id="heater_bar" class="heater-bar" x="341" y="198" width="0" height="4" rx="2"/>
  </g>

  <!-- Heat recovery and power -->
  <g text-anchor="middle">
    <text class="label" x="200" y="108">Recovered heat</text>
    <text id="recovered_power" class="value big recovered" x="200" y="132">–</text>
    <text class="label" x="200" y="160">Total power</text>
    <text id="total_power" class="value" x="200" y="180">–</text>
  </g>

  <!-- Rotary heat exchanger -->
  <g data-key="recovery_efficiency">
    <rect x="150" y="214" width="100" height="160" rx="6" fill="url(#rotorFill)"/>
    <text class="label light" x="200" y="234" text-anchor="middle">Efficiency</text>
    <text id="recovery_efficiency" class="value big light" x="200" y="258" text-anchor="middle">–</text>
    <g id="rotor_spin">
      <path d="M200 274 A22 22 0 1 1 178 296" fill="none" stroke="var(--sa-light)" stroke-width="2.5" marker-end="url(#arrowHead)"/>
    </g>
    <text class="label light" x="200" y="344" text-anchor="middle">Rotor</text>
    <text id="rotor_output" class="value light" x="200" y="364" text-anchor="middle">–</text>
  </g>

  <!-- Mode and ECO -->
  <text id="mode" class="mode" x="200" y="412" text-anchor="middle">–</text>
  <g id="eco" data-key="eco_offset">
    <path class="leaf" d="M281 416 C281 402 290 396 303 396 C303 410 295 416 285 416 Z M283 414 L298 401"/>
    <text id="eco_offset" class="value small" x="307" y="411" text-anchor="start"></text>
  </g>
</svg>`;

const STYLE = `
  :host {
    --sa-cold: #3d7fd6;
    --sa-warm: #e0583a;
    --sa-exhaust: #8b93a1;
    --sa-supply: #5fae4b;
    --sa-light: #ffffff;
    --sa-text: var(--primary-text-color, #e1e1e1);
    --sa-muted: var(--secondary-text-color, #9b9b9b);
    --sa-part: var(--sa-part-color, #c9ccd1);
  }
  ha-card { padding: 12px 12px 8px; }
  .title { font-size: 1.1em; font-weight: 500; color: var(--sa-text); margin: 0 4px 6px; }
  .warning { color: var(--error-color, #db4437); padding: 8px 4px; }
  svg.diagram { display: block; width: 100%; height: auto; font-family: var(--ha-font-family-body, Roboto, sans-serif); }
  text { fill: var(--sa-text); }
  .heading text { font-size: 15px; font-weight: 600; }
  .temp text { font-size: 15px; }
  .setpoint { font-size: 11px; fill: var(--sa-warm); }
  .label { font-size: 11px; fill: var(--sa-muted); }
  .value { font-size: 14px; }
  .value.small { font-size: 12px; }
  .value.big { font-size: 20px; font-weight: 500; }
  .recovered { fill: var(--sa-supply); }
  .light { fill: var(--sa-light); }
  .label.light { opacity: 0.85; }
  .mode { font-size: 17px; font-weight: 500; }
  .filter-body { fill: #2b3038; stroke: #4a515c; stroke-width: 1.5; }
  .filter-label { font-size: 7px; letter-spacing: 1px; fill: #9aa3af; }
  .pleats { fill: none; stroke: #c9ccd1; stroke-width: 1.6; stroke-linejoin: round; }
  .fan circle { fill: var(--sa-part); }
  .fan text { font-size: 13px; fill: #22252a; }
  .filter.warn .filter-body { stroke: #f2c94c; }
  .filter.alarm .filter-body { stroke: #eb5757; }
  .badge { display: none; }
  .filter.warn .badge, .filter.alarm .badge { display: inline; }
  .badge circle { fill: #f2c94c; stroke: var(--card-background-color, #1c1f24); stroke-width: 2; }
  .filter.alarm .badge circle { fill: #eb5757; }
  .badge text { font-size: 10px; font-weight: 700; fill: #1c1f24; }
  #filter_remaining.warn { fill: #f2c94c; }
  #filter_remaining.alarm { fill: #eb5757; }
  .heater-body { fill: #2b3038; stroke: #4a515c; stroke-width: 1.5; }
  .heater-label { font-size: 8px; letter-spacing: 1px; fill: #9aa3af; }
  .coil { fill: none; stroke: #6b7280; stroke-width: 2.5; stroke-linecap: round; }
  #heater_output { font-size: 13px; fill: #c4c9d0; }
  .heater-track { fill: #3d434d; }
  .heater-bar { fill: #ff7a45; }
  .heater.on .heater-body { stroke: #ff7a45; }
  .heater.on .coil { stroke: #ff8a50; filter: drop-shadow(0 0 3px #ff5a1f); }
  .heater.on #heater_output { fill: #ffb38a; font-weight: 500; }
  ha-card { display: block; position: relative; }
  .settings { position: absolute; top: 4px; right: 4px; width: 28px; height: 28px; padding: 4px; border: none;
    border-radius: 50%; background: transparent; cursor: pointer; }
  .settings:hover { background: rgba(127, 127, 127, 0.15); }
  .settings svg { width: 20px; height: 20px; display: block; }
  .settings path { fill: var(--sa-muted); }
  .settings:hover path { fill: var(--sa-text); }
  .settings.hidden { display: none; }
  .leaf { fill: var(--sa-supply); stroke: #2f6b25; stroke-width: 1.2; }
  #eco.off { opacity: 0.25; }
  #eco.hidden { display: none; }
  .flow path { stroke: rgba(255, 255, 255, 0.45); stroke-dasharray: 2 16; animation: sa-flow linear infinite; animation-duration: 0s; }
  .flow path.still { animation: none; opacity: 0; }
  @keyframes sa-flow { to { stroke-dashoffset: -36; } }
  #rotor_spin { transform-origin: 200px 296px; transform-box: view-box; }
  #rotor_spin.spinning { animation: sa-spin linear infinite; }
  @keyframes sa-spin { to { transform: rotate(360deg); } }
  [data-entity] { cursor: pointer; }
  @media (prefers-reduced-motion: reduce) {
    .flow path, #rotor_spin.spinning { animation: none; }
  }
`;

class SystemairAirflowCard extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    this._config = config || {};
    this._entities = null;
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
    }
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card>
      ${this._config.title ? `<div class="title"></div>` : ""}
      <div class="warning" hidden></div>
      <button class="settings" id="settings" title="Device settings" aria-label="Device settings">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12,15.5A3.5,3.5 0 0,1 8.5,12A3.5,3.5 0 0,1 12,8.5A3.5,3.5 0 0,1 15.5,12A3.5,3.5 0 0,1 12,15.5M19.43,12.97C19.47,12.65 19.5,12.33 19.5,12C19.5,11.67 19.47,11.34 19.43,11L21.54,9.37C21.73,9.22 21.78,8.95 21.66,8.73L19.66,5.27C19.54,5.05 19.27,4.96 19.05,5.05L16.56,6.05C16.04,5.66 15.5,5.32 14.87,5.07L14.5,2.42C14.46,2.18 14.25,2 14,2H10C9.75,2 9.54,2.18 9.5,2.42L9.13,5.07C8.5,5.32 7.96,5.66 7.44,6.05L4.95,5.05C4.73,4.96 4.46,5.05 4.34,5.27L2.34,8.73C2.21,8.95 2.27,9.22 2.46,9.37L4.57,11C4.53,11.34 4.5,11.67 4.5,12C4.5,12.33 4.53,12.65 4.57,12.97L2.46,14.63C2.27,14.78 2.21,15.05 2.34,15.27L4.34,18.73C4.46,18.95 4.73,19.03 4.95,18.95L7.44,17.94C7.96,18.34 8.5,18.68 9.13,18.93L9.5,21.58C9.54,21.82 9.75,22 10,22H14C14.25,22 14.46,21.82 14.5,21.58L14.87,18.93C15.5,18.67 16.04,18.34 16.56,17.94L19.05,18.95C19.27,19.03 19.54,18.95 19.66,18.73L21.66,15.27C21.78,15.05 21.73,14.78 21.54,14.63L19.43,12.97Z"/></svg>
      </button>
      ${SVG}
    </ha-card>`;
    if (this._config.title) {
      this.shadowRoot.querySelector(".title").textContent = this._config.title;
    }
    this.shadowRoot.querySelector("svg.diagram").addEventListener("click", (ev) => this._onClick(ev));
    this.shadowRoot.getElementById("settings").addEventListener("click", (ev) => {
      ev.stopPropagation();
      this._openSettings();
    });
    if (this._hass) {
      this._update();
    }
  }

  set hass(hass) {
    this._hass = hass;
    if (this._config) {
      this._update();
    }
  }

  getCardSize() {
    return 8;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  // Find this unit's entities by the integration's translation keys.
  _resolveEntities() {
    const registry = this._hass.entities || {};
    const own = Object.values(registry).filter((entry) => entry.platform === PLATFORM);
    let deviceId = this._config.device_id;
    if (!deviceId) {
      const climate = own.find((entry) => entry.entity_id.startsWith("climate.") && entry.device_id);
      deviceId = climate ? climate.device_id : undefined;
    }
    this._deviceId = deviceId;
    const found = {};
    for (const [key, [domain, translationKey]] of Object.entries(ENTITY_KEYS)) {
      const match = own.find(
        (entry) =>
          entry.device_id === deviceId &&
          entry.translation_key === translationKey &&
          entry.entity_id.startsWith(`${domain}.`)
      );
      if (match) {
        found[key] = match.entity_id;
      }
    }
    return { ...found, ...(this._config.entities || {}) };
  }

  _state(key) {
    const entityId = this._entities[key];
    return entityId ? this._hass.states[entityId] : undefined;
  }

  _number(key) {
    const state = this._state(key);
    if (!state) return undefined;
    const value = parseFloat(state.state);
    return Number.isFinite(value) ? value : undefined;
  }

  _formatNumber(value, digits) {
    if (value === undefined) return "–";
    const locale = this._hass.locale?.language || this._hass.language || undefined;
    try {
      return value.toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits });
    } catch (_err) {
      return value.toFixed(digits);
    }
  }

  _format(key, digits, unit) {
    const value = this._number(key);
    if (value === undefined) return "–";
    return `${this._formatNumber(value, digits)}${unit}`;
  }

  _set(id, text, entityKey) {
    const node = this.shadowRoot.getElementById(id);
    if (!node) return;
    if (node.textContent !== text) node.textContent = text;
    const entityId = this._entities[entityKey || id];
    if (entityId) node.setAttribute("data-entity", entityId);
    else node.removeAttribute("data-entity");
  }

  // Exhaust air ends up between outdoor and extract air. A reading outside that
  // range (such as 0.0 °C from an EFT input with no sensor fitted) is ignored.
  _plausibleExhaust(value) {
    if (value === undefined) return false;
    const outdoor = this._number("outdoor_temperature");
    const extract = this._number("extract_temperature");
    if (outdoor === undefined || extract === undefined) return true;
    const margin = 1.5;
    return value >= Math.min(outdoor, extract) - margin && value <= Math.max(outdoor, extract) + margin;
  }

  _filterDays() {
    const state = this._state("filter_remaining");
    if (!state) return undefined;
    const value = parseFloat(state.state);
    if (!Number.isFinite(value)) return undefined;
    const perDay = { s: 86400, min: 1440, h: 24, d: 1, w: 1 / 7 };
    const factor = perDay[state.attributes.unit_of_measurement];
    return factor ? value / factor : undefined;
  }

  // Days since the filter change was due: last replacement plus the filter period.
  _filterDaysLate() {
    const replaced = this._state("filter_replaced");
    const months = this._number("filter_period");
    if (!replaced || months === undefined) return undefined;
    const due = new Date(replaced.state);
    if (Number.isNaN(due.getTime())) return undefined;
    due.setMonth(due.getMonth() + months);
    const late = Math.floor((Date.now() - due.getTime()) / 86400000);
    return late >= 0 ? late : undefined;
  }

  _openSettings() {
    if (!this._deviceId) return;
    window.history.pushState(null, "", `/config/devices/device/${this._deviceId}`);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  _updateFilter() {
    const days = this._filterDays();
    const active = (key) => {
      const state = this._state(key);
      return Boolean(state) && state.state !== "Inactive" && !["unknown", "unavailable"].includes(state.state);
    };
    const alarm = active("filter_alarm") || (days !== undefined && days <= 0);
    const warn = !alarm && (active("filter_warning") || (days !== undefined && days <= 14));
    let text = "–";
    if (alarm) {
      const late = this._filterDaysLate();
      text = late === undefined ? "Change" : `${this._formatNumber(late, 0)} d late`;
    } else if (days !== undefined) text = `${this._formatNumber(Math.max(Math.round(days), 0), 0)} d`;
    this._set("filter_remaining", text);
    const label = this.shadowRoot.getElementById("filter_remaining");
    label.classList.toggle("alarm", alarm);
    label.classList.toggle("warn", warn);
    const filters = this.shadowRoot.getElementById("filters");
    filters.classList.toggle("alarm", alarm);
    filters.classList.toggle("warn", warn);
  }

  _setFlow(id, fanPercent) {
    const path = this.shadowRoot.getElementById(id);
    if (!path) return;
    if (!fanPercent || fanPercent <= 0) {
      path.classList.add("still");
      return;
    }
    path.classList.remove("still");
    // Faster dashes for a faster fan: 3 s per cycle at 10 %, 0.5 s at 100 %.
    const seconds = Math.max(0.5, 3 - (Math.min(fanPercent, 100) - 10) / 36);
    path.style.animationDuration = `${seconds.toFixed(2)}s`;
  }

  _update() {
    if (!this.shadowRoot || !this._hass) return;
    this._entities = this._resolveEntities();
    const warning = this.shadowRoot.querySelector(".warning");
    if (!this._entities.climate && !this._entities.supply_temperature) {
      warning.textContent = "No Systemair unit found. Set device_id in the card configuration.";
      warning.hidden = false;
    } else {
      warning.hidden = true;
    }

    this._set("outdoor_temperature", this._format("outdoor_temperature", 1, " °C"));
    this._set("supply_temperature", this._format("supply_temperature", 1, " °C"));
    this._set("extract_temperature", this._format("extract_temperature", 1, " °C"));
    this._set("extract_humidity", this._format("extract_humidity", 0, " % RH"));

    // Exhaust: a real sensor when one is configured, otherwise estimated from the
    // heat the rotor takes out of the extract air.
    if (this._plausibleExhaust(this._number("exhaust_temperature"))) {
      this._set("exhaust_temperature", this._format("exhaust_temperature", 1, " °C"));
    } else {
      const extract = this._number("extract_temperature");
      const recovered = this._number("recovered_power");
      const airflow = this._number("extract_airflow");
      let text = "–";
      if (extract !== undefined && recovered !== undefined && airflow) {
        let estimate = extract - recovered / (airflow * AIR_W_PER_M3H_K);
        // Exhaust air can't leave colder than outdoor air or warmer than extract air.
        const outdoor = this._number("outdoor_temperature");
        if (outdoor !== undefined) {
          estimate = Math.min(Math.max(estimate, Math.min(outdoor, extract)), Math.max(outdoor, extract));
        }
        text = `≈${this._formatNumber(estimate, 1)} °C`;
      }
      this._set("exhaust_temperature", text, "recovered_power");
    }

    // The user setpoint applies to the air the unit controls: supply, room or extract.
    const climate = this._state("climate");
    const target = climate ? parseFloat(climate.attributes.temperature) : NaN;
    const controlMode = this._state("control_mode")?.state;
    const setpoint = this.shadowRoot.getElementById("setpoint");
    setpoint.setAttribute("x", controlMode === "extract_air" || controlMode === "room_air" ? "290" : "360");
    const prefix = controlMode === "room_air" ? "Room set" : "Set";
    this._set("setpoint", Number.isFinite(target) ? `${prefix} ${this._formatNumber(target, 0)} °C` : "", "climate");

    const supplyFan = this._number("supply_fan");
    const extractFan = this._number("extract_fan");
    this._set("supply_fan", this._format("supply_fan", 0, " %"));
    this._set("extract_fan", this._format("extract_fan", 0, " %"));
    this._set("supply_airflow", this._format("supply_airflow", 0, " m³/h"));
    this._set("extract_airflow", this._format("extract_airflow", 0, " m³/h"));
    this._setFlow("flow_outdoor", supplyFan);
    this._setFlow("flow_supply", supplyFan);
    this._setFlow("flow_extract", extractFan);
    this._setFlow("flow_exhaust", extractFan);

    this._set("recovered_power", this._format("recovered_power", 0, " W"));
    this._set("total_power", this._format("total_power", 0, " W"));
    this._set("recovery_efficiency", this._format("recovery_efficiency", 0, " %"));
    const rotor = this._number("rotor_output");
    this._set("rotor_output", this._format("rotor_output", 0, " %"));
    const spin = this.shadowRoot.getElementById("rotor_spin");
    if (rotor && rotor > 0) {
      spin.classList.add("spinning");
      // 1 turn per 6 s at full output, slower at part load.
      spin.style.animationDuration = `${(600 / Math.max(rotor, 10)).toFixed(1)}s`;
    } else {
      spin.classList.remove("spinning");
    }

    const heaterOn = this._state("heater_active");
    const heaterPercent = this._number("heater_output");
    const isOn = heaterOn ? heaterOn.state === "on" : heaterPercent > 0;
    let heaterText = "–";
    if (heaterPercent !== undefined) heaterText = isOn || heaterPercent > 0 ? this._format("heater_output", 0, " %") : "Off";
    else if (heaterOn) heaterText = isOn ? "On" : "Off";
    this._set("heater_output", heaterText);
    const heater = this.shadowRoot.getElementById("heater");
    heater.classList.toggle("on", Boolean(isOn));
    const share = Math.min(Math.max(heaterPercent || 0, 0), 100) / 100;
    this.shadowRoot.getElementById("heater_bar").setAttribute("width", (38 * share).toFixed(1));
    // Brighter coil at higher output.
    heater.querySelector(".coil").style.opacity = isOn ? String(0.55 + 0.45 * share) : "";

    this._updateFilter();
    this.shadowRoot.getElementById("settings").classList.toggle("hidden", !this._deviceId);

    const eco = this.shadowRoot.getElementById("eco");
    const ecoActive = this._state("eco_active");
    eco.classList.toggle("hidden", !ecoActive && !this._entities.eco_offset);
    eco.classList.toggle("off", !ecoActive || ecoActive.state !== "on");
    const offset = this._number("eco_offset");
    this._set("eco_offset", offset === undefined ? "ECO" : `ECO −${this._formatNumber(Math.abs(offset), 1)} °C`, "eco_offset");

    let mode = "–";
    if (climate) {
      if (climate.state === "off") {
        mode = "Off";
      } else {
        const preset = PRESET_LABELS[climate.attributes.preset_mode] || climate.attributes.preset_mode;
        const fan = FAN_LABELS[climate.attributes.fan_mode] || climate.attributes.fan_mode;
        mode = [preset, fan].filter(Boolean).join(" - ") || "–";
      }
    }
    this._set("mode", mode, "climate");
    // Measure once the card is laid out.
    requestAnimationFrame(() => this._fitMode());
  }

  // Keep the mode centred under the rotor; shrink long mode names to fit between
  // the filter status and the ECO leaf.
  _fitMode() {
    const node = this.shadowRoot.getElementById("mode");
    node.style.fontSize = "";
    const maxWidth = 146;
    let width = 0;
    try {
      width = node.getComputedTextLength();
    } catch (_err) {
      return;
    }
    if (width > maxWidth) {
      node.style.fontSize = `${Math.max(11, Math.floor((17 * maxWidth) / width))}px`;
    }
  }

  _onClick(ev) {
    const target = ev.composedPath().find((node) => node.getAttribute && node.getAttribute("data-entity"));
    let entityId = target ? target.getAttribute("data-entity") : undefined;
    if (!entityId) {
      const group = ev.composedPath().find((node) => node.getAttribute && node.getAttribute("data-key"));
      entityId = group ? this._entities[group.getAttribute("data-key")] : undefined;
    }
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }));
  }
}

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE, SystemairAirflowCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: CARD_TYPE,
    name: "Systemair airflow",
    description: "Schematic of the ventilation unit with live temperatures, fans, heat recovery and power.",
    preview: true,
  });
}
