/**
 * Evo schedule card: one heating channel's 8 periods across 24 hours.
 *
 * Reads the attributes of the channel's "current setpoint" sensor. Dragging a
 * point only changes a draft in the browser. Nothing is sent until Save is
 * pressed, which calls microclimate_evo.set_schedule once.
 */
const DOMAIN = "microclimate_evo";
const ACTION = "set_schedule";
const DAY = 1440; // minutes
const LAST_MINUTE = DAY - 1;
const TEMP_MIN = 5;
const TEMP_MAX = 40;
const TEMP_STEP = 0.5; // the thermostat works in half degrees
const RAMP_MAX = 180;
const DRAG_MINUTES = 5;
const DRAG_START_PX = 4;
const HEIGHT = 250;
const PLOT = { left: 42, right: 12, top: 34, bottom: 24 };
const SAVED_WAIT_MS = 5000;

const READ_ONLY = {
  offline: "The thermostat is offline, so the schedule can't be changed.",
  unit: "The thermostat is set to °F. This card can only change schedules in °C.",
  mode: "The channel isn't in Multi mode, so it isn't using this schedule. Choose Multi in the Microclimate app to edit it here.",
  control: "The channel is in fixed control, so these values are output power, not temperatures. They can't be changed here.",
  order: "The stored period times are out of order. Correct them in the Microclimate app before editing here.",
  action: "This version of the Microclimate Evo integration can't save schedules. Update it to edit here.",
};

const pad = (n) => String(n).padStart(2, "0");
const clamp = (n, low, high) => Math.min(Math.max(n, low), high);
const toStep = (degrees) => Math.round(degrees / TEMP_STEP) * TEMP_STEP;

export const toMinutes = (text) => {
  const match = /^(\d{1,2}):(\d{2})/.exec(text ?? "");
  return match ? Number(match[1]) * 60 + Number(match[2]) : null;
};
export const toText = (minutes) => `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;

/**
 * The setpoint line as segments over yesterday, today and tomorrow, so that
 * today's part is complete after clipping. Each ramp ends at its period's time.
 * Where the previous period is closer than the ramp, how the thermostat
 * behaves is not known: the segment joins the two points and is marked unsure.
 */
export function segments(points, ramp) {
  const sorted = [...points].sort((a, b) => a.t - b.t);
  const all = [-DAY, 0, DAY].flatMap((offset) => sorted.map((p) => ({ t: p.t + offset, v: p.v })));
  const found = [];
  for (let i = 1; i < all.length; i++) {
    const from = all[i - 1];
    const to = all[i];
    const start = Math.max(from.t, to.t - ramp);
    if (start > from.t) found.push({ t1: from.t, v1: from.v, t2: start, v2: from.v, unsure: false });
    found.push({
      t1: start, v1: from.v, t2: to.t, v2: to.v,
      // One minute short is too little to matter, and 22:00 to 23:59 is common.
      unsure: ramp - (to.t - from.t) > 1 && from.v !== to.v,
    });
  }
  return found;
}

export function valueAt(points, ramp, t) {
  const segment = segments(points, ramp).find((s) => t >= s.t1 && t < s.t2);
  if (!segment) return null;
  const part = (t - segment.t1) / (segment.t2 - segment.t1);
  return { v: segment.v1 + part * (segment.v2 - segment.v1), unsure: segment.unsure };
}

/** The times a period may take without passing its neighbours. */
export function timeLimits(points, index) {
  return [
    index > 0 ? points[index - 1].t + 1 : 0,
    index < points.length - 1 ? points[index + 1].t - 1 : LAST_MINUTE,
  ];
}

/** Snap to the grid, but keep the starting value until it has really been moved. */
const snap = (value, start, step) =>
  Math.abs(value - start) < step / 2 ? start : Math.round(value / step) * step;

const STYLE = `
  :host { display: block; }
  ha-card { padding: 16px; box-sizing: border-box; height: 100%; }
  [hidden] { display: none !important; }
  header { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; margin-bottom: 4px; }
  h2 { margin: 0; font-size: 16px; font-weight: 500; line-height: 24px; overflow-wrap: anywhere; }
  .live { color: var(--secondary-text-color); font-size: 14px; white-space: nowrap; }
  .notice { margin: 8px 0; padding: 8px 12px; border-radius: 8px; font-size: 14px; line-height: 20px;
    background: var(--secondary-background-color); color: var(--primary-text-color); }
  .notice.error { border-left: 4px solid var(--error-color, #db4437); }
  .notice.done { border-left: 4px solid var(--success-color, #43a047); }
  .plot { position: relative; height: ${HEIGHT}px; user-select: none; -webkit-user-select: none; }
  svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: hidden; }
  .unused svg .line { opacity: 0.5; }
  .grid { stroke: var(--divider-color); stroke-width: 1; }
  .tick { fill: var(--secondary-text-color); font-size: 12px; font-variant-numeric: tabular-nums; }
  .line { stroke: var(--primary-color); stroke-width: 2; fill: none; stroke-linecap: round; }
  .line.unsure { stroke-dasharray: 2 5; }
  .saved { stroke: var(--secondary-text-color); stroke-width: 1.5; fill: none; opacity: 0.55; }
  .now, .cross { stroke: var(--secondary-text-color); stroke-width: 1; }
  .cross { opacity: 0.6; }
  .point { position: absolute; width: 44px; height: 44px; margin: -22px 0 0 -22px; padding: 0; border: 0;
    background: none; touch-action: none; cursor: grab; -webkit-tap-highlight-color: transparent; outline: none; }
  .point::after { content: ""; position: absolute; inset: 15px; border-radius: 50%; box-sizing: border-box;
    background: var(--primary-color); box-shadow: 0 0 0 2px var(--ha-card-background, var(--card-background-color, #fff)); }
  .point.edited::after { background: var(--ha-card-background, var(--card-background-color, #fff)); border: 3px solid var(--primary-color); }
  .point.selected { z-index: 1; }
  .point.selected::after { inset: 12px; }
  .point:focus-visible { outline: none; }
  .point:focus-visible::after { outline: 2px solid var(--primary-text-color); outline-offset: 3px; }
  .point.fixed { cursor: pointer; touch-action: auto; }
  .dragging, .dragging .point { cursor: grabbing; }
  .bubble { position: absolute; top: 0; transform: translateX(-50%); padding: 2px 8px; border-radius: 6px;
    font-size: 13px; line-height: 20px; white-space: nowrap; pointer-events: none; font-variant-numeric: tabular-nums;
    background: var(--primary-text-color); color: var(--ha-card-background, var(--card-background-color, #fff)); }
  .key { margin: 4px 0 0; color: var(--secondary-text-color); font-size: 13px; line-height: 18px; }
  .edit { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr) minmax(0, 1fr); align-items: end; gap: 8px 12px; margin-top: 8px; }
  .period { grid-column: 1 / -1; display: flex; align-items: center; justify-content: center; height: 44px; font-weight: 500; }
  .period span { min-width: 64px; text-align: center; }
  label { display: grid; gap: 2px; color: var(--secondary-text-color); font-size: 12px; }
  input { box-sizing: border-box; width: 100%; min-width: 0; height: 44px; padding: 0 10px; font: inherit; font-size: 16px; border-radius: 8px;
    border: 1px solid var(--divider-color); background: transparent; color: var(--primary-text-color);
    color-scheme: inherit; font-variant-numeric: tabular-nums; }
  button.plain, button.save { height: 44px; padding: 0 16px; border-radius: 8px; border: 0; font: inherit; font-size: 14px;
    font-weight: 500; cursor: pointer; background: none; color: var(--primary-color); }
  button.step { padding: 0; width: 44px; font-size: 20px; }
  button.save { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  button:disabled, input:disabled { opacity: 0.5; cursor: default; }
  button:focus-visible, input:focus-visible, summary:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px; margin-top: 12px; }
  .actions p { margin: 0; flex: 1 1 160px; font-size: 14px; line-height: 20px; }
  details { margin-top: 12px; font-size: 14px; }
  summary { cursor: pointer; line-height: 32px; color: var(--secondary-text-color); }
  table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
  th { text-align: left; font-weight: 500; color: var(--secondary-text-color); }
  th, td { padding: 6px 4px; border-top: 1px solid var(--divider-color); }
  td + td, th + th { text-align: right; }
`;

const BODY = `
  <ha-card>
    <header><h2></h2><span class="live"></span></header>
    <div class="notice reason" hidden></div>
    <div class="plot" hidden><svg aria-hidden="true"></svg><div class="points"></div><div class="bubble" hidden></div></div>
    <p class="key" hidden></p>
    <div class="edit" hidden>
      <div class="period">
        <button class="plain step previous" aria-label="Previous period">‹</button>
        <span></span>
        <button class="plain step next" aria-label="Next period">›</button>
      </div>
      <label>Time<input class="time" type="time"></label>
      <label>Temp (°C)<input class="value" type="number" min="${TEMP_MIN}" max="${TEMP_MAX}" step="${TEMP_STEP}" inputmode="decimal"></label>
      <label>Ramp (min)<input class="ramp" type="number" min="0" max="${RAMP_MAX}" step="1" inputmode="numeric"></label>
    </div>
    <div class="notice message" role="status" hidden></div>
    <div class="actions" hidden>
      <p></p>
      <button class="plain discard">Discard</button>
      <button class="save">Save to thermostat</button>
    </div>
    <details hidden><summary>All periods</summary>
      <table><thead><tr><th>Period</th><th>Time</th><th class="unit"></th></tr></thead><tbody></tbody></table>
    </details>
  </ha-card>`;

class EvoScheduleCard extends HTMLElement {
  constructor() {
    super();
    this._edits = new Map(); // period index -> {t, v}
    this._rampEdit = null;
    this._selected = 0;
    this._message = null;
    this._width = 0;
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${STYLE}</style>${BODY}`;
    this._el = (selector) => root.querySelector(selector);
    this._buildPoints();
    this._listen();
  }

  static getStubConfig(hass) {
    const entity = Object.keys(hass.states).find((id) => isSchedule(hass, id));
    return { entity: entity ?? "" };
  }

  static getConfigForm() {
    return {
      schema: [
        {
          name: "entity",
          required: true,
          selector: { entity: { filter: { integration: DOMAIN, domain: "sensor", device_class: "temperature" } } },
        },
        { name: "title", selector: { text: {} } },
      ],
      computeLabel: (field) => (field.name === "entity" ? "Current setpoint sensor" : "Title"),
      computeHelper: (field) =>
        field.name === "entity" ? "The heating channel's current setpoint. It holds the schedule." : undefined,
    };
  }

  setConfig(config) {
    if (!config.entity) throw new Error("Choose the current setpoint sensor of a heating channel");
    if (config.entity !== this._config?.entity) this._clearDraft();
    this._config = config;
    this._render();
  }

  set hass(hass) {
    const id = this._config?.entity;
    const changed =
      !this._hass || this._hass.states[id] !== hass.states[id] || this._hass.services !== hass.services;
    this._hass = hass;
    if (changed) this._render();
  }

  getCardSize() {
    return 7;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  connectedCallback() {
    this._observer = new ResizeObserver(([entry]) => {
      this._width = entry.contentRect.width;
      this._render();
    });
    this._observer.observe(this._el(".plot"));
    this._timer = setInterval(() => this._render(), 60000); // moves the "now" line
    this._render();
  }

  disconnectedCallback() {
    this._observer.disconnect();
    clearInterval(this._timer);
    this._drag = null;
  }

  // State

  get _state() {
    return this._hass?.states[this._config?.entity];
  }

  /** The schedule Home Assistant last read, or null if there is none to show. */
  _live() {
    const attributes = this._state?.attributes;
    if (!Array.isArray(attributes?.schedule)) return null;
    const points = attributes.schedule.map((p) => ({ t: toMinutes(p.time), v: p.temperature }));
    if (!points.length || points.some((p) => p.t === null || typeof p.v !== "number")) return null;
    return { points, ramp: attributes.ramp ?? 0, unit: attributes.schedule_unit ?? "°C" };
  }

  _reason() {
    const { editable, read_only_reason: reason } = this._state.attributes;
    if (!editable) return READ_ONLY[reason] ?? "This schedule can't be changed at the moment.";
    return this._hass.services[DOMAIN]?.[ACTION] ? null : READ_ONLY.action;
  }

  /** Periods that have not been edited follow the thermostat. */
  _draft(live) {
    return {
      points: live.points.map((p, i) => this._edits.get(i) ?? p),
      ramp: this._rampEdit ?? live.ramp,
    };
  }

  _clearDraft() {
    this._edits.clear();
    this._rampEdit = null;
    this._drag = null;
  }

  _setPoint(index, change) {
    const live = this._live();
    if (!live) return;
    const next = { ...this._draft(live).points[index], ...change };
    this._edits.set(index, { t: Math.round(next.t), v: toStep(next.v) });
    this._message = null;
    this._render();
  }

  /** Forget edits that match the thermostat, such as those just saved. */
  _prune(live) {
    if (this._drag || this._saving) return;
    for (const [i, edit] of this._edits) {
      if (edit.t === live.points[i]?.t && edit.v === live.points[i]?.v) this._edits.delete(i);
    }
    if (this._rampEdit === live.ramp) this._rampEdit = null;
  }

  // Input

  _buildPoints() {
    this._points = Array.from({ length: 8 }, (_, i) => {
      const button = document.createElement("button");
      button.className = "point";
      button.dataset.index = i;
      this._el(".points").append(button);
      return button;
    });
  }

  _listen() {
    const plot = this._el(".plot");
    plot.addEventListener("pointerdown", (ev) => this._pointerDown(ev));
    plot.addEventListener("pointermove", (ev) => this._pointerMove(ev));
    plot.addEventListener("pointerup", (ev) => this._pointerEnd(ev, true));
    plot.addEventListener("pointercancel", (ev) => this._pointerEnd(ev, false));
    plot.addEventListener("pointerleave", () => this._setCross(null));
    // Keeps a drag from scrolling the page or opening Home Assistant's sidebar on a phone.
    plot.addEventListener(
      "touchstart",
      (ev) => {
        if (ev.target.closest(".point") && this._canEdit) {
          ev.preventDefault();
          ev.stopPropagation();
        }
      },
      { passive: false },
    );
    plot.addEventListener("keydown", (ev) => this._keyDown(ev));
    plot.addEventListener("focusin", (ev) => this._select(Number(ev.target.dataset.index)));
    // A screen reader's "activate" arrives as a click without a pointer.
    plot.addEventListener("click", (ev) => {
      const point = ev.target.closest(".point");
      if (point && ev.detail === 0) this._select(Number(point.dataset.index));
    });

    this._el(".previous").addEventListener("click", () => this._select((this._selected + 7) % 8));
    this._el(".next").addEventListener("click", () => this._select((this._selected + 1) % 8));
    this._el(".time").addEventListener("change", (ev) => this._timeTyped(ev.target));
    this._el(".value").addEventListener("change", (ev) => this._valueTyped(ev.target));
    this._el(".ramp").addEventListener("change", (ev) => this._rampTyped(ev.target));
    this._el(".discard").addEventListener("click", () => {
      this._clearDraft();
      this._message = null;
      this._render();
    });
    this._el(".save").addEventListener("click", () => this._save());
  }

  _select(index) {
    if (!Number.isInteger(index) || index === this._selected) return;
    this._selected = index;
    this._render();
  }

  _position(ev) {
    const box = this._el(".plot").getBoundingClientRect();
    return { x: ev.clientX - box.left, y: ev.clientY - box.top };
  }

  _pointerDown(ev) {
    if (!ev.target.closest(".point") || !ev.isPrimary || ev.button !== 0) return;
    const at = this._position(ev);
    // Touch areas overlap when periods are close, so take the nearest point.
    const { points } = this._draft(this._live());
    const distance = (p) => Math.hypot(this._scale.x(p.t) - at.x, this._scale.y(p.v) - at.y);
    const index = points.reduce((best, p, i) => (distance(p) < distance(points[best]) ? i : best), 0);
    ev.preventDefault();
    this._cross = null;
    this._selected = index;
    this._points[index].focus({ preventScroll: true });
    if (this._canEdit) {
      this._el(".plot").setPointerCapture(ev.pointerId);
      this._drag = { id: ev.pointerId, index, at, start: points[index], before: this._edits.get(index), moved: false };
    }
    this._render();
  }

  _pointerMove(ev) {
    const at = this._position(ev);
    const drag = this._drag;
    if (!drag) {
      if (ev.pointerType === "mouse") this._setCross(ev.target.closest(".point") ? null : at.x);
      return;
    }
    if (ev.pointerId !== drag.id) return;
    const dx = at.x - drag.at.x;
    const dy = at.y - drag.at.y;
    if (!drag.moved && Math.hypot(dx, dy) < DRAG_START_PX) return;
    drag.moved = true;
    const { points } = this._draft(this._live());
    const [low, high] = timeLimits(points, drag.index);
    const { minutesPerPx, degreesPerPx, low: axisLow, high: axisHigh } = this._scale;
    const t = snap(drag.start.t + dx * minutesPerPx, drag.start.t, DRAG_MINUTES);
    const v = snap(drag.start.v - dy * degreesPerPx, drag.start.v, TEMP_STEP);
    this._setPoint(drag.index, {
      t: clamp(t, low, high),
      v: clamp(v, Math.max(TEMP_MIN, axisLow), Math.min(TEMP_MAX, axisHigh)),
    });
  }

  _pointerEnd(ev, keep) {
    const drag = this._drag;
    if (!drag || ev.pointerId !== drag.id) return;
    this._drag = null;
    if (!keep) {
      // The system took the touch over, so the move was not finished.
      if (drag.before) this._edits.set(drag.index, drag.before);
      else this._edits.delete(drag.index);
    }
    this._render();
  }

  _setCross(x) {
    if (this._drag || x === this._cross) return;
    this._cross = x;
    this._render();
  }

  _keyDown(ev) {
    const index = Number(ev.target.dataset?.index);
    const move = {
      ArrowLeft: [-DRAG_MINUTES, 0], ArrowRight: [DRAG_MINUTES, 0], ArrowDown: [0, -TEMP_STEP], ArrowUp: [0, TEMP_STEP],
    }[ev.key];
    if (!move || !Number.isInteger(index) || !this._canEdit) return;
    ev.preventDefault();
    const { points } = this._draft(this._live());
    this._setPoint(index, {
      t: clamp(points[index].t + move[0], ...timeLimits(points, index)),
      v: clamp(points[index].v + move[1], TEMP_MIN, TEMP_MAX),
    });
  }

  /** Put a typed number within its limits, and say so if it had to change. */
  _typed(value, low, high, describe, round = (n) => n) {
    const kept = round(clamp(value, low, high));
    const message = kept === value ? null : { text: describe, error: false };
    return { kept, message };
  }

  _timeTyped(input) {
    const live = this._live();
    const value = toMinutes(input.value);
    if (live && value !== null && this._canEdit) {
      const [low, high] = timeLimits(this._draft(live).points, this._selected);
      const { kept, message } = this._typed(value, low, high,
        `Period ${this._selected + 1} has to stay between ${toText(low)} and ${toText(high)}, so that it doesn't pass the periods next to it.`);
      this._setPoint(this._selected, { t: kept });
      this._message = message;
    }
    this._render(true);
  }

  _valueTyped(input) {
    if (Number.isFinite(input.valueAsNumber) && this._canEdit) {
      const { kept, message } = this._typed(input.valueAsNumber, TEMP_MIN, TEMP_MAX,
        `Temperatures have to be from ${TEMP_MIN} to ${TEMP_MAX} °C, in steps of ${TEMP_STEP}.`, toStep);
      this._setPoint(this._selected, { v: kept });
      this._message = message;
    }
    this._render(true);
  }

  _rampTyped(input) {
    if (Number.isFinite(input.valueAsNumber) && this._canEdit) {
      const { kept, message } = this._typed(Math.round(input.valueAsNumber), 0, RAMP_MAX,
        `The ramp has to be from 0 to ${RAMP_MAX} minutes.`);
      this._rampEdit = kept;
      this._message = message;
    }
    this._render(true);
  }

  // Saving

  async _save() {
    const live = this._live();
    if (this._saving || !live || !this._canEdit) return;
    const draft = this._draft(live);
    // The integration rounds every setpoint it writes, so expect the same back.
    const wanted = { ...draft, points: draft.points.map((p) => ({ ...p, v: toStep(p.v) })) };
    if (!inOrder(wanted.points)) return;
    const data = {
      entity_id: this._config.entity,
      periods: wanted.points.map((p) => ({ time: toText(p.t), temperature: p.v })),
    };
    if (wanted.ramp !== live.ramp) data.ramp = wanted.ramp;
    this._saving = true;
    this._message = null;
    this._render();
    try {
      await this._hass.callService(DOMAIN, ACTION, data, undefined, false);
      // Home Assistant skips an unavailable entity without an error, so check the result.
      if (await this._waitFor(wanted)) {
        this._clearDraft();
        this._message = { text: "Saved. The schedule was stored and read back.", done: true };
      } else {
        this._message = {
          text: "No error was reported, but the thermostat's schedule doesn't match what you saved. Check it in the Microclimate app.",
          error: true,
        };
      }
    } catch (err) {
      this._message = { text: `The save failed. ${err?.message ?? err}`, error: true };
      // Some values may have been stored, so read them again.
      this._hass
        .callService("homeassistant", "update_entity", { entity_id: this._config.entity }, undefined, false)
        .catch(() => {});
    } finally {
      this._saving = false;
      this._render();
    }
  }

  async _waitFor(wanted) {
    const end = Date.now() + SAVED_WAIT_MS;
    for (;;) {
      const live = this._live();
      if (
        live && live.ramp === wanted.ramp &&
        live.points.every((p, i) => p.t === wanted.points[i].t && p.v === wanted.points[i].v)
      ) return true;
      if (Date.now() > end) return false;
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
  }

  // Drawing

  _show(selector, visible) {
    this._el(selector).hidden = !visible;
  }

  _render(resetInputs = false) {
    if (!this._config || !this._hass) return;
    const state = this._state;
    const live = this._live();
    this._el("h2").textContent = this._config.title || titleOf(this._hass, this._config.entity);
    for (const part of [".plot", "details"]) this._show(part, live);
    if (!live) {
      this._canEdit = false;
      for (const part of [".key", ".edit", ".message", ".actions"]) this._show(part, false);
      this._el(".live").textContent = "";
      this._show(".reason", true);
      this._el(".reason").textContent = !state
        ? `${this._config.entity} was not found.`
        : state.state === "unavailable"
          ? "The schedule is unavailable because Home Assistant can't read the thermostat."
          : Array.isArray(state.attributes.schedule)
            ? "A period has no time or temperature, so the schedule can't be drawn."
            : "This entity has no schedule. Choose the current setpoint sensor of a heating channel.";
      return;
    }
    this._prune(live);
    const reason = this._reason();
    this._canEdit = !reason && !this._saving;
    const draft = this._draft(live);
    const setpoint = Number(state.state);
    this._el(".live").textContent =
      state.state !== "" && Number.isFinite(setpoint) ? `Now ${setpoint.toFixed(1)} ${live.unit}` : "";
    this._show(".reason", reason);
    this._el(".reason").textContent = reason ?? "";
    this._renderPlot(live, draft, Boolean(reason));
    this._renderEditor(draft, reason, resetInputs);
    this._renderActions(live, draft, reason);
    this._renderTable(live, draft);
  }

  _renderPlot(live, draft, readOnly) {
    const width = this._width;
    if (width < 80) return;
    const plot = this._el(".plot");
    plot.classList.toggle("dragging", Boolean(this._drag?.moved));
    plot.classList.toggle("unused", this._state.attributes.read_only_reason === "mode");

    // The axis stays still during a drag, so the point stays under the finger.
    if (!this._drag || !this._range) {
      const values = [...live.points, ...draft.points].map((p) => p.v);
      const room = live.unit === "%" ? 5 : 3;
      this._range = [Math.floor(Math.min(...values) - room), Math.ceil(Math.max(...values) + room)];
    }
    const [low, high] = this._range;
    const w = width - PLOT.left - PLOT.right;
    const h = HEIGHT - PLOT.top - PLOT.bottom;
    const x = (t) => PLOT.left + (t / DAY) * w;
    const y = (v) => PLOT.top + ((high - v) / (high - low)) * h;
    this._scale = { x, y, low, high, minutesPerPx: DAY / w, degreesPerPx: (high - low) / h };

    const parts = [`<clipPath id="area"><rect x="${PLOT.left}" y="0" width="${w}" height="${HEIGHT}"/></clipPath>`];
    const step = [1, 2, 5, 10, 20, 50].find((s) => (high - low) / s <= 6) ?? 100;
    for (let v = Math.ceil(low / step) * step; v <= high; v += step) {
      parts.push(`<line class="grid" x1="${PLOT.left}" x2="${width - PLOT.right}" y1="${y(v)}" y2="${y(v)}"/>`);
      parts.push(`<text class="tick" x="${PLOT.left - 16}" y="${y(v) + 4}" text-anchor="end">${v}</text>`);
    }
    const hours = w < 360 ? 6 : 3;
    for (let hour = 0; hour <= 24; hour += hours) {
      const anchor = hour === 24 ? "end" : "middle";
      const left = hour === 24 ? width - PLOT.right + 8 : x(hour * 60);
      parts.push(`<text class="tick" x="${left}" y="${HEIGHT - 4}" text-anchor="${anchor}">${pad(hour)}:00</text>`);
    }
    const line = (s, kind) =>
      `<line class="${kind}" x1="${x(s.t1)}" y1="${y(s.v1)}" x2="${x(s.t2)}" y2="${y(s.v2)}"/>`;
    const now = this._now();
    const lines = segments(draft.points, draft.ramp);
    parts.push(`<g clip-path="url(#area)">`);
    parts.push(`<line class="now" x1="${x(now)}" x2="${x(now)}" y1="${PLOT.top}" y2="${PLOT.top + h}"/>`);
    if (this._changed(live, draft)) {
      parts.push(...segments(live.points, live.ramp).map((s) => line(s, "saved")));
    }
    parts.push(...lines.map((s) => line(s, s.unsure ? "line unsure" : "line")));
    parts.push("</g>");

    const bubble = this._el(".bubble");
    let label = null;
    if (this._drag || plot.contains(this.shadowRoot.activeElement)) {
      const p = draft.points[this._selected];
      label = { at: x(p.t), text: `Period ${this._selected + 1} · ${toText(p.t)} · ${p.v.toFixed(1)} ${live.unit}` };
    }
    if (this._cross != null && !this._drag) {
      const t = clamp(Math.round((this._cross - PLOT.left) * this._scale.minutesPerPx), 0, LAST_MINUTE);
      const found = valueAt(draft.points, draft.ramp, t);
      if (found) {
        parts.push(`<line class="cross" x1="${x(t)}" x2="${x(t)}" y1="${PLOT.top - 8}" y2="${PLOT.top + h}"/>`);
        label = { at: x(t), text: `${toText(t)} · ${found.unsure ? "about " : ""}${found.v.toFixed(1)} ${live.unit}` };
      }
    }
    // Every value above is a number this card worked out, so there is nothing to escape.
    this._el("svg").innerHTML = parts.join("");
    bubble.hidden = !label;
    if (label) {
      bubble.textContent = label.text;
      const half = bubble.offsetWidth / 2;
      bubble.style.left = `${clamp(label.at, half, width - half)}px`;
    }

    this._points.forEach((button, i) => {
      const p = draft.points[i];
      button.hidden = !p;
      if (!p) return;
      button.style.left = `${x(p.t)}px`;
      button.style.top = `${y(p.v)}px`;
      button.classList.toggle("selected", i === this._selected);
      button.classList.toggle("edited", this._edits.has(i));
      button.classList.toggle("fixed", !this._canEdit);
      button.setAttribute(
        "aria-label",
        `Period ${i + 1}, ${toText(p.t)}, ${p.v.toFixed(1)} ${live.unit}${readOnly ? "" : ". Use the arrow keys to move it"}`,
      );
    });

    const notes = [];
    if (this._changed(live, draft)) notes.push("Grey line: the schedule on the thermostat now.");
    if (lines.some((s) => s.unsure)) {
      notes.push("Dotted: these periods are closer together than the ramp, so the thermostat's real path isn't known.");
    }
    this._show(".key", notes.length);
    this._el(".key").textContent = notes.join(" ");
  }

  /** Minutes since midnight in Home Assistant's time zone, which the thermostat is assumed to share. */
  _now() {
    const text = new Intl.DateTimeFormat("en-GB", {
      hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: this._hass.config?.time_zone,
    }).format(new Date());
    return toMinutes(text);
  }

  _renderEditor(draft, reason, resetInputs) {
    this._show(".edit", !reason);
    this._el(".period span").textContent = `Period ${this._selected + 1}`;
    const p = draft.points[this._selected];
    const active = this.shadowRoot.activeElement;
    for (const [selector, value] of [[".time", toText(p.t)], [".value", p.v.toFixed(1)], [".ramp", String(draft.ramp)]]) {
      const input = this._el(selector);
      input.disabled = !this._canEdit;
      if ((input !== active || resetInputs) && input.value !== value) input.value = value;
    }
  }

  _changed(live, draft) {
    return (
      draft.ramp !== live.ramp ||
      draft.points.some((p, i) => p.t !== live.points[i].t || p.v !== live.points[i].v)
    );
  }

  _renderActions(live, draft, reason) {
    const changed = this._changed(live, draft);
    const ordered = inOrder(draft.points);
    this._show(".message", this._message);
    this._el(".message").textContent = this._message?.text ?? "";
    this._el(".message").classList.toggle("error", Boolean(this._message?.error));
    this._el(".message").classList.toggle("done", Boolean(this._message?.done));
    this._show(".actions", changed || this._saving);
    const periods = draft.points.filter((p, i) => p.t !== live.points[i].t || p.v !== live.points[i].v).length;
    const what = [
      periods ? `${periods} ${periods === 1 ? "period" : "periods"}` : "",
      draft.ramp !== live.ramp ? "the ramp" : "",
    ].filter(Boolean).join(" and ");
    this._el(".actions p").textContent = this._saving
      ? "Saving. This can take up to a minute."
      : ordered
        ? `You've changed ${what}.${this._message?.error ? "" : " Not sent yet."}`
        : "The thermostat's schedule changed while you were editing, and the times are now out of order. Move a period or discard your changes.";
    this._el(".save").disabled = !this._canEdit || !ordered || Boolean(reason);
    this._el(".save").textContent = this._saving ? "Saving…" : "Save to thermostat";
    this._el(".discard").disabled = Boolean(this._saving);
  }

  _renderTable(live, draft) {
    this._el(".unit").textContent = live.unit === "%" ? "Output (%)" : `Temperature (${live.unit})`;
    this._el("tbody").replaceChildren(
      ...draft.points.map((p, i) => {
        const row = document.createElement("tr");
        for (const text of [i + 1, toText(p.t), p.v.toFixed(1)]) {
          row.append(Object.assign(document.createElement("td"), { textContent: text }));
        }
        return row;
      }),
    );
  }
}

const inOrder = (points) => points.every((p, i) => i === 0 || p.t > points[i - 1].t);

const isSchedule = (hass, id) => id.startsWith("sensor.") && Array.isArray(hass.states[id]?.attributes.schedule);

function titleOf(hass, id) {
  const name = hass.states[id]?.attributes.friendly_name ?? id;
  return name.replace(/ current setpoint$/i, " schedule");
}

// Home Assistant replaces the browser's element registry while it starts, and
// anything registered before that is lost. Its own element comes after.
customElements.whenDefined("home-assistant").then(() => {
  if (customElements.get("evo-schedule-card")) return;
  customElements.define("evo-schedule-card", EvoScheduleCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "evo-schedule-card",
    name: "Evo schedule",
    description: "A heating channel's 8 periods as a graph you can edit by dragging.",
    preview: true,
    documentationURL: "https://github.com/dark-web/ha_microclimate_evo#schedule-card",
    getEntitySuggestion: (hass, id) =>
      isSchedule(hass, id) ? { config: { type: "custom:evo-schedule-card", entity: id } } : null,
  });
});
