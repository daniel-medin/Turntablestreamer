"use strict";

const byId = (id) => document.getElementById(id);
let state;
let connected = false;
let roomSignature = "";
let formLoaded = false;
let statePending = false;
let dragging = false;
const meterFloor = -56;
const segmentCount = 28;
const units = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 1 });
const roomMessages = new Map([
  ["Speaker unavailable", "Högtalaren är inte tillgänglig"],
  ["Sonos is already in use", "Sonos spelar redan något annat"],
  ["Select every room in this Sonos group", "Välj alla rum i Sonos-gruppen"],
  ["Paused on Sonos", "Pausad i Sonos"],
  ["Playback changed on Sonos", "Uppspelningen ändrades i Sonos"],
  ["Playback command failed. Retrying while requested.", "Uppspelningen misslyckades. Försöker igen."],
  ["Stop pending until the speaker reconnects", "Stoppar när högtalaren är tillgänglig igen"],
]);

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined) element.textContent = value;
  return element;
}

const meters = ["L", "R"].map((channel) => {
  const row = node("div", "meter-row");
  const bars = node("div", "bars");
  bars.setAttribute("role", "meter");
  bars.setAttribute("aria-label", channel === "L" ? "Vänster kanal" : "Höger kanal");
  bars.setAttribute("aria-valuemin", String(meterFloor));
  bars.setAttribute("aria-valuemax", "0");
  const segments = Array.from({ length: segmentCount }, () => node("span", "bar"));
  bars.append(...segments);
  const clip = node("span", "clip", "CLIP");
  row.append(node("span", "", channel), bars, clip);
  byId("meters").append(row);
  return { bars, segments, clip };
});

function report(message = "") {
  byId("message").textContent = message;
  byId("message").hidden = !message;
}

async function api(path, method = "GET", data) {
  const response = await fetch(path, {
    method,
    headers: method === "GET" ? {} : {
      "X-Turntablestreamer": "control",
      "Content-Type": "application/json",
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : "Begäran misslyckades.");
  }
  return response.json();
}

function meterIndex(db) {
  return Math.max(0, Math.min(segmentCount, Math.ceil((db - meterFloor) / -meterFloor * segmentCount)));
}

function drawStatus(status) {
  const badge = byId("connection");
  badge.className = connected ? "badge live" : "badge";
  badge.textContent = connected ? "Online" : "Frånkopplad";
  byId("signal").textContent = status.signal ? "Signal detekterad" : "Väntar på signal";
  byId("signal").classList.toggle("live", status.signal);
  byId("device").textContent = status.device;
  byId("input-error").hidden = !status.input_error;
  byId("input-error").textContent = status.input_error ? "Ingen ljudingång. Kontrollera ALSA-enheten och USB-anslutningen." : "";
  const playback = byId("transport");
  playback.disabled = !connected || (!status.desired && !state?.settings.selected.length);
  playback.textContent = status.desired ? "■  Stoppa streaming" : "▷  Starta streaming";
  byId("playback-state").textContent = !connected ? "Ansluter igen…" :
    status.active.length ? "Spelar vinyl" :
    status.desired ? (status.stream_ready ? "Väntar på högtalare" : "Väntar på ljudström") :
    status.auto_hold ? "Automatik pausad till nästa skiva" :
    status.stream_ready ? "Redo att spela" : "Ljudström otillgänglig";
  status.meters.forEach((channel, index) => {
    const { bars, segments, clip } = meters[index];
    const level = meterIndex(channel.peak);
    const hold = meterIndex(channel.hold);
    bars.setAttribute("aria-valuenow", String(Math.max(meterFloor, Math.round(channel.peak))));
    segments.forEach((segment, i) => {
      segment.classList.toggle("on", i < level);
      segment.classList.toggle("hold", i === hold - 1);
    });
    clip.classList.toggle("on", channel.clipping);
  });
  const peak = Math.max(...status.meters.map((channel) => channel.peak));
  byId("level").textContent = peak > -96 ? units.format(peak) + " dBFS" : "−∞ dBFS";
  if (state) drawRooms();
}

function drawRooms() {
  const { speakers, status, settings } = state;
  const key = JSON.stringify([speakers, settings.selected, status.notes, status.active, connected]);
  const container = byId("rooms");
  // Keep the focused control and the native volume slider stable while polling.
  if (key === roomSignature || dragging || container.contains(document.activeElement)) return;
  roomSignature = key;
  const known = new Set(speakers.map((room) => room.id));
  const missing = settings.selected.filter((id) => !known.has(id)).map((id) => ({
    id, name: "Tidigare vald högtalare", coordinator: id, available: false,
  }));
  const list = [...speakers, ...missing];
  list.sort((a, b) => Number(b.available) - Number(a.available) ||
    Number(settings.selected.includes(b.id)) - Number(settings.selected.includes(a.id)) ||
    a.name.localeCompare(b.name, "sv"));
  if (!list.length) {
    container.replaceChildren(node("p", "muted", "Inga Sonos-högtalare hittades."));
    return;
  }
  container.replaceChildren(...list.map((room) => roomRow(room, speakers, settings, status)));
}

function roomRow(room, speakers, settings, status) {
  const article = node("article", room.available ? "room" : "room offline");
  const selection = node("label", "room-main");
  const icon = node("span", "speaker-icon");
  icon.setAttribute("aria-hidden", "true");
  const info = node("span", "room-info");
  const group = speakers.find((item) => item.id === room.coordinator && item.id !== room.id);
  const attributes = [room.model ? room.name : "", group ? "Grupperad med " + group.name : "",
    !room.available ? "Frånkopplad" : "", status.active.includes(room.id) ? "Spelar" : ""].filter(Boolean);
  info.append(node("strong", "", room.model || room.name), node("small", "", attributes.join(" · ")));
  const check = node("input");
  check.type = "checkbox";
  check.checked = settings.selected.includes(room.id);
  check.disabled = !connected || (!room.available && !check.checked);
  check.setAttribute("aria-label", "Välj " + room.name);
  check.addEventListener("change", () => void runAction(async () => {
    const ids = new Set(state.settings.selected);
    if (check.checked) ids.add(room.id);
    else ids.delete(room.id);
    state.settings = await api("/api/destinations", "PUT", { selected: [...ids] });
  }, check));
  selection.append(icon, info, check);
  article.append(selection);
  if (room.available) article.append(roomControls(room, speakers));
  const note = status.notes[room.id] || status.notes[room.coordinator];
  if (note) article.append(node("p", "room-note", roomMessages.get(note) || note));
  return article;
}

function roomControls(room, speakers) {
  const controls = node("div", "speaker-controls");
  const target = "/api/speakers/" + encodeURIComponent(room.id);
  const volume = node("input");
  volume.type = "range";
  volume.min = "0";
  volume.max = "100";
  volume.value = room.volume;
  volume.disabled = !connected;
  volume.setAttribute("aria-label", "Volym i " + room.name);
  const value = node("output", "", room.volume);
  volume.addEventListener("pointerdown", () => { dragging = true; });
  volume.addEventListener("input", () => { value.value = volume.value; });
  volume.addEventListener("change", () => void runAction(async () => {
    await api(target, "PATCH", { volume: Number(volume.value) });
  }, volume));
  const volumeLabel = node("label");
  volumeLabel.append(volume, value);

  const mute = node("button", "", room.muted ? "Slå på ljud" : "Tysta");
  mute.type = "button";
  mute.disabled = !connected;
  mute.setAttribute("aria-pressed", String(room.muted));
  mute.addEventListener("click", () => void runAction(async () => {
    await api(target, "PATCH", { mute: !room.muted });
  }, mute));

  const group = node("select");
  group.setAttribute("aria-label", "Grupp för " + room.name);
  group.disabled = !connected;
  const placeholder = new Option("Gruppera…", "", true, true);
  placeholder.disabled = true;
  group.add(placeholder);
  if (room.coordinator !== room.id || speakers.some((item) => item.id !== room.id && item.coordinator === room.id)) {
    group.add(new Option("Lämna grupp", room.id));
  }
  speakers.filter((item) => item.available && item.id !== room.id &&
    item.id === item.coordinator && item.id !== room.coordinator).forEach((item) => {
    group.add(new Option("Med " + item.name, item.id));
  });
  group.disabled ||= group.options.length === 1;
  group.addEventListener("change", () => void runAction(async () => {
    await api(target + "/group", "PUT", { coordinator: group.value === room.id ? null : group.value });
    group.value = "";
  }, group));
  controls.append(volumeLabel, mute, group);
  return controls;
}

function populateSettings() {
  if (!state) return;
  const form = byId("settings-form");
  for (const [name, value] of Object.entries({ ...state.settings.audio, ...state.settings.automatic })) {
    const input = form.elements.namedItem(name);
    if (!input) continue;
    if (input.type === "checkbox") input.checked = value;
    else input.value = value;
  }
  formLoaded = true;
  byId("save-settings").disabled = false;
}

function updateSettingsSummary() {
  const { audio, automatic } = state.settings;
  byId("auto").checked = automatic.enabled;
  byId("auto").disabled = !connected;
  byId("format").textContent = units.format(audio.sample_rate / 1000) + " kHz · " +
    audio.bit_depth + " bit · Stereo · MP3 " + audio.bitrate + " kbps";
  if (!formLoaded) populateSettings();
}

async function refreshState() {
  if (statePending) return;
  statePending = true;
  try {
    state = await api("/api/state");
    updateSettingsSummary();
    drawStatus(state.status);
  } finally {
    statePending = false;
  }
}

async function runAction(action, control) {
  report();
  if (control) control.disabled = true;
  try {
    await action();
  } catch (error) {
    report(error.message);
  } finally {
    if (control) control.disabled = false;
    roomSignature = "";
    await refreshState().catch((error) => report(error.message));
  }
}

async function diagnostics() {
  const info = await api("/api/diagnostics");
  byId("network").textContent = info.hostname + " · " + location.host;
  const link = byId("local-stream");
  link.hidden = !info.stream_path;
  if (info.stream_path) link.href = info.stream_path;
  byId("logs").textContent = info.logs.join("\n") || "Inga loggmeddelanden.";
}

function connect() {
  const url = new URL("/ws", location.href);
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const websocket = new WebSocket(url);
  websocket.addEventListener("open", () => {
    connected = true;
    void refreshState().catch((error) => report(error.message));
  });
  websocket.addEventListener("message", ({ data }) => {
    const status = JSON.parse(data);
    if (state) state.status = status;
    drawStatus(status);
  });
  websocket.addEventListener("close", () => {
    connected = false;
    if (state) {
      updateSettingsSummary();
      drawStatus(state.status);
    }
    setTimeout(connect, 2000);
  });
}

for (const tab of ["dashboard", "settings"]) {
  byId(tab + "-tab").addEventListener("click", () => {
    const settings = tab === "settings";
    byId("dashboard").hidden = settings;
    byId("settings").hidden = !settings;
    byId("dashboard-tab").setAttribute("aria-pressed", String(!settings));
    byId("settings-tab").setAttribute("aria-pressed", String(settings));
    if (settings) void diagnostics().catch((error) => report(error.message));
  });
}
window.addEventListener("pointerup", () => { dragging = false; });
window.addEventListener("pointercancel", () => { dragging = false; });
byId("transport").addEventListener("click", () => void runAction(() =>
  api("/api/playback", "POST", { start: !state.status.desired }), byId("transport")));
byId("discover").addEventListener("click", () => void runAction(async () => {
  await api("/api/discovery", "POST");
  setTimeout(() => void refreshState().catch(() => {}), 2500);
}, byId("discover")));
byId("auto").addEventListener("change", () => void runAction(() =>
  api("/api/automatic", "PUT", { start: byId("auto").checked }), byId("auto")));
byId("refresh-logs").addEventListener("click", () => void diagnostics().catch((error) => report(error.message)));
byId("settings-form").addEventListener("submit", (event) => {
  event.preventDefault();
  void runAction(async () => {
    const form = event.target.elements;
    const audio = { device: form.device.value, codec: form.codec.value };
    for (const name of ["sample_rate", "bit_depth", "bitrate", "capture_buffer_ms", "gain_db", "highpass_hz"]) {
      audio[name] = Number(form[name].value);
    }
    const automatic = { enabled: state.settings.automatic.enabled, allow_interrupt: form.allow_interrupt.checked };
    for (const name of ["threshold_db", "activation_seconds", "hysteresis_db", "silence_seconds"]) {
      automatic[name] = Number(form[name].value);
    }
    state.settings = await api("/api/settings", "PUT", { audio, automatic });
    populateSettings();
  }, byId("save-settings"));
});

connect();
setInterval(() => {
  if (connected) void refreshState().catch(() => {});
}, 4000);
