"use strict";

const byId = (id) => document.getElementById(id);
let state;
let connected = false;
let roomSignature = "";
let airplaySignature = "";
let formLoaded = false;
let statePending = false;
let dragging = false;
const meterFloor = -56;
const segmentCount = 28;
const units = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 1 });
const roomMessages = new Map([
  ["Speaker unavailable", "Högtalaren är inte tillgänglig"],
  ["Sonos is already in use", "Sonos spelar redan något annat"],
  ["Sonos group changed", "Uppdaterar Sonos-gruppen…"],
  ["Separate Sonos group", "Rummet tillhör en annan grupp. Gruppera om i Sonos för att spela i synk."],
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
  byId("alert-detail").textContent = status.next_beep_seconds != null && status.next_beep_seconds <= 50 ?
    "Nästa tre pip om " + status.next_beep_seconds + " s" : "Efter 1 min · sedan var 30:e sekund";
  byId("device").textContent = status.device;
  byId("input-error").hidden = !status.input_error;
  byId("input-error").textContent = status.input_error ? "Ingen ljudingång. Kontrollera ALSA-enheten och USB-anslutningen." : "";
  byId("local-flac").hidden = !status.lossless_ready;
  const playback = byId("transport");
  const destinations = state?.settings.selected.length || (state?.airplay && state.settings.selected_airplay.length);
  playback.disabled = !connected || (!status.desired && !destinations);
  playback.textContent = status.desired ? "■  Stoppa streaming" : "▷  Starta streaming";
  byId("playback-state").textContent = !connected ? "Ansluter igen…" :
    status.active.length ? "Spelar vinyl" :
    status.airplay_feeding ? "Skickar vinyl till AirPlay" :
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
  if (state) {
    drawRooms();
    drawAirPlay();
  }
}

function drawAirPlay() {
  const { airplay, settings } = state;
  const section = byId("airplay-section");
  section.hidden = !airplay;
  if (!airplay) return;
  const root = byId("airplay-rooms");
  const key = JSON.stringify([airplay, settings.selected_airplay, connected]);
  if (key === airplaySignature || root.contains(document.activeElement)) return;
  airplaySignature = key;
  if (!airplay.outputs.length) {
    const message = airplay.online ? "Inga AirPlay-högtalare hittades." : "OwnTone är inte tillgänglig.";
    root.replaceChildren(node("p", "muted", message));
    return;
  }
  root.replaceChildren(...airplay.outputs.map((output) => {
    const item = node("article", "room");
    const label = node("label", "room-main");
    const icon = node("span", "speaker-icon");
    icon.setAttribute("aria-hidden", "true");
    const selected = node("input");
    selected.type = "checkbox";
    selected.checked = settings.selected_airplay.includes(output.id);
    selected.disabled = !connected;
    selected.addEventListener("change", () => void runAction(async () => {
      const ids = new Set(state.settings.selected_airplay);
      if (selected.checked) ids.add(output.id);
      else ids.delete(output.id);
      state.settings = await api("/api/airplay/destinations", "PUT", { selected: [...ids] });
    }, selected));
    const target = "/api/airplay/" + encodeURIComponent(output.id);
    label.append(icon, node("strong", "", output.name), selected);
    item.append(label);
    const controls = node("div", "speaker-controls");
    const volume = node("input");
    volume.type = "range";
    volume.min = "0";
    volume.max = "100";
    volume.value = output.volume;
    volume.disabled = !connected;
    volume.setAttribute("aria-label", "Volym i " + output.name);
    const level = node("output", "", output.volume);
    volume.addEventListener("input", () => { level.value = volume.value; });
    volume.addEventListener("change", () => void runAction(() =>
      api(target, "PATCH", { volume: Number(volume.value) }), volume));
    const volumeLabel = node("label");
    volumeLabel.append(volume, level);
    controls.append(volumeLabel);
    if (output.requires_auth && (output.needs_auth_key || !selected.checked)) {
      const pair = node("button", "", "Ange AirPlay-kod");
      pair.disabled = !connected;
      pair.addEventListener("click", () => {
        const pin = window.prompt("Ange koden som visas på AirPlay-enheten.");
        if (pin) void runAction(() => api(target, "PATCH", { pin }), pair);
      });
      controls.append(pair);
    }
    item.append(controls);
    return item;
  }));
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
  const group = speakers.filter((item) => room.available && item.available &&
    item.coordinator === room.coordinator && item.id !== room.id);
  const attributes = [room.model ? room.name : "", room.auto_joined ? "Tillfälligt grupperad" :
    group.length ? "Grupperad med " + group.map((item) => item.name).join(", ") : "",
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
    else {
      ids.delete(room.id);
      if (!room.auto_joined) {
        for (const member of group) ids.delete(member.id);
      }
    }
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
  byId("airplay-automatic").hidden = !state.airplay;
  const form = byId("settings-form");
  for (const [name, value] of Object.entries({ ...state.settings.audio, ...state.settings.automatic })) {
    const input = form.elements.namedItem(name);
    if (!input) continue;
    if (input.type === "checkbox") input.checked = value;
    else input.value = value;
  }
  const { equalizer } = state.settings.audio;
  form.elements.eq_enabled.checked = equalizer.enabled;
  form.elements.eq_headroom.value = equalizer.headroom_db;
  byId("eq-bands").replaceChildren(...equalizer.bands.map((band, index) => {
    const row = node("div", "eq-band");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", "EQ-band " + (index + 1));
    for (const [key, title, min, max, step] of [
      ["frequency_hz", "Frekvens (Hz)", 20, 15000, "1"],
      ["gain_db", "Förstärkning (dB)", -12, 12, "any"],
      ["q", "Q", 0.1, 10, "any"],
    ]) {
      const label = node("label", "", title);
      const input = node("input");
      input.type = "number";
      input.name = "eq_" + index + "_" + key;
      input.min = min;
      input.max = max;
      input.step = step;
      input.required = true;
      input.value = band[key];
      label.append(input);
      row.append(label);
    }
    return row;
  }));
  formLoaded = true;
  byId("save-settings").disabled = false;
}

function updateSettingsSummary() {
  const { audio, automatic } = state.settings;
  byId("auto").checked = automatic.enabled;
  byId("auto").disabled = !connected;
  byId("end-alert").checked = state.settings.end_alert;
  byId("end-alert").disabled = !connected;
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
  const network = info.network.map((link) => link.interface + " " + link.addresses.join(", "));
  byId("network").textContent = [info.hostname, ...(network.length ? network : [location.host])].join(" · ");
  byId("maintenance").hidden = !info.maintenance;
  byId("wifi").hidden = !info.maintenance;
  const saved = byId("wifi-profile");
  const current = saved.value;
  saved.replaceChildren(...info.wifi_profiles.map((profile) =>
    new Option(profile.name + (profile.connected ? " (anslutet)" : ""), profile.id,
      profile.connected, profile.connected)));
  if (info.wifi_profiles.some((profile) => profile.id === current)) saved.value = current;
  saved.disabled = !saved.options.length;
  byId("wifi-empty").hidden = !saved.disabled;
  byId("wifi-connect").disabled = saved.disabled;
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
byId("end-alert").addEventListener("change", () => void runAction(() =>
  api("/api/end-alert", "PUT", { enabled: byId("end-alert").checked }), byId("end-alert")));
byId("refresh-logs").addEventListener("click", () => void diagnostics().catch((error) => report(error.message)));
byId("wifi-connect").addEventListener("click", () => void runAction(async () => {
  const profile = byId("wifi-profile").value;
  await api("/api/network/wifi", "POST", { profile });
  report("Wi-Fi-anslutning begärd. Uppdatera diagnostiken för aktuell IP-adress.");
  setTimeout(() => void diagnostics().catch(() => {}), 2500);
}, byId("wifi-connect")));
for (const button of document.querySelectorAll("[data-system-action]")) {
  button.addEventListener("click", async () => {
    if (!window.confirm(button.textContent + "? Uppspelningen avbryts.")) return;
    try {
      await api("/api/system", "POST", { action: button.dataset.systemAction, confirmed: true });
      report("Kommandot skickades. Anslutningen kan brytas.");
    } catch (error) {
      report(error.message);
    }
  });
}
byId("settings-form").addEventListener("submit", (event) => {
  event.preventDefault();
  void runAction(async () => {
    const form = event.target.elements;
    const audio = { device: form.device.value, codec: form.codec.value };
    audio.lossless_enabled = form.lossless_enabled.checked;
    for (const name of ["sample_rate", "bit_depth", "bitrate", "capture_buffer_ms", "gain_db", "highpass_hz"]) {
      audio[name] = Number(form[name].value);
    }
    audio.equalizer = {
      enabled: form.eq_enabled.checked,
      headroom_db: Number(form.eq_headroom.value),
      bands: state.settings.audio.equalizer.bands.map((_, index) =>
        Object.fromEntries(["frequency_hz", "gain_db", "q"].map((key) =>
          [key, Number(form["eq_" + index + "_" + key].value)]))),
    };
    const automatic = {
      enabled: state.settings.automatic.enabled,
      allow_interrupt: form.allow_interrupt.checked,
      airplay_enabled: form.airplay_enabled.checked,
    };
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
