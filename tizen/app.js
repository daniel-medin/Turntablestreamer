"use strict";

const byId = (id) => document.getElementById(id);
const audio = byId("audio");
const segmentCount = 22;
const floor = -54;
const db = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 1 });
let state;
let fetching = false;
let changing = false;
let revision = 0;
const pendingLevels = new Map();
let playingTV = false;
let audioTimeout;

const meters = ["L", "R"].map((channel) => {
  const row = document.createElement("div");
  row.className = "meter-row";
  const label = document.createElement("span");
  label.textContent = channel;
  const bars = document.createElement("div");
  bars.className = "bars";
  bars.setAttribute("role", "meter");
  bars.setAttribute("aria-label", channel === "L" ? "Vänster kanal" : "Höger kanal");
  bars.setAttribute("aria-valuemin", String(floor));
  bars.setAttribute("aria-valuemax", "0");
  const segments = Array.from({ length: segmentCount }, () => {
    const bar = document.createElement("span");
    bar.className = "bar";
    bars.append(bar);
    return bar;
  });
  row.append(label, bars);
  byId("meters").append(row);
  return { bars, segments };
});

function message(text = "") {
  byId("message").textContent = text;
}

async function request(path, method = "GET", data) {
  const headers = { Authorization: tvAuthorization };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    headers["X-Turntablestreamer"] = "control";
  }
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch(serverOrigin + "/tv-api/" + path, {
      method, headers, body: JSON.stringify(data), credentials: "omit", signal: controller.signal,
    });
    if (response.status === 401) {
      const error = new Error("TV-appens åtkomst till Pi:n behöver förnyas.");
      error.unauthorized = true;
      throw error;
    }
    if (!response.ok) throw new Error("Kommandot kunde inte genomföras.");
    return await response.json();
  } finally {
    clearTimeout(timeout);
  }
}

function drawRooms() {
  const root = byId("rooms");
  const focused = document.activeElement?.dataset.room;
  const signature = JSON.stringify(state.speakers.map((room) => [
    room.id, room.name, room.model, room.available, room.coordinator, room.auto_joined,
    state.status.notes[room.coordinator],
    state.settings.selected.includes(room.id), state.status.active.includes(room.id),
  ]));
  if (signature === root.dataset.signature) return;
  root.dataset.signature = signature;
  byId("group-hint").hidden = true;
  const options = state.speakers.map((room) => {
    const selected = state.settings.selected.includes(room.id);
    const peers = state.speakers.filter((item) => room.available && item.available &&
      item.coordinator === room.coordinator && item.id !== room.id);
    if (peers.length) byId("group-hint").hidden = false;
    const button = document.createElement("button");
    button.className = "room";
    button.type = "button";
    button.dataset.room = room.id;
    button.setAttribute("aria-pressed", String(selected));
    button.disabled = !room.available && !selected;
    button.textContent = room.name;
    const detail = document.createElement("span");
    detail.className = "detail";
    detail.textContent = state.status.active.includes(room.id) ? "Spelar" :
      !room.available ? "Frånkopplad" : selected ? "Vald" : room.model || "Sonos";
    if (state.status.notes[room.coordinator] === "Separate Sonos group") {
      detail.textContent = "Annan grupp · gruppera om i Sonos";
    } else if (room.auto_joined) {
      detail.textContent += " · tillfälligt grupperad";
    } else if (peers.length) {
      detail.textContent += " · med " + peers.map((peer) => peer.name).join(", ");
    }
    button.append(detail);
    button.addEventListener("click", () => {
      const ids = new Set(state.settings.selected);
      if (selected) {
        ids.delete(room.id);
        if (!room.auto_joined) {
          for (const peer of peers) ids.delete(peer.id);
        }
      } else {
        ids.add(room.id);
      }
      void change("destinations", "PUT", { selected: [...ids] });
    });
    return button;
  });
  if (!options.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Söker efter Sonos-rum på nätverket…";
    options.push(empty);
  }
  root.replaceChildren(...options);
  if (focused) (options.find((button) => button.dataset.room === focused && !button.disabled) ||
    document.querySelector("#dashboard button:enabled"))?.focus();
}

function drawVolumes() {
  const root = byId("volumes");
  const rooms = state.speakers.filter((room) => room.available && state.settings.selected.includes(room.id));
  const signature = JSON.stringify(rooms.map((room) => [room.id, room.name]));
  byId("volume-panel").hidden = !rooms.length;
  if (root.dataset.signature !== signature) {
    const focused = document.activeElement?.dataset.volume;
    root.dataset.signature = signature;
    const buttons = rooms.map((room) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "volume";
      button.dataset.volume = room.id;
      button.innerHTML = '<span class="volume-name"></span><span class="volume-track"><span class="volume-fill"></span></span><span class="volume-value"></span>';
      button.querySelector(".volume-name").textContent = room.name;
      button.addEventListener("click", () => adjustLevel(room.id));
      return button;
    });
    root.replaceChildren(...buttons);
    if (focused) {
      const previous = buttons.find((button) => button.dataset.volume === focused);
      (previous || buttons[0] || document.querySelector("#dashboard button:enabled"))?.focus();
    }
  }
  rooms.forEach((room, index) => {
    const button = root.children[index];
    const level = pendingLevels.get(room.id) || room;
    button.querySelector(".volume-fill").style.width = level.volume + "%";
    button.querySelector(".volume-value").textContent = level.muted ? "Av · " + level.volume : level.volume;
    button.classList.toggle("muted", level.muted);
    button.setAttribute("aria-label", room.name + ", volym " + level.volume + (level.muted ? ", ljud av" : ""));
  });
}

function adjustLevel(id, step) {
  if (byId("connection").className !== "online") return;
  const pending = pendingLevels.get(id);
  const current = pending || state.speakers.find((room) => room.id === id);
  const volume = Math.max(0, Math.min(100, current.volume + (step || 0)));
  const muted = step === undefined ? !current.muted : current.muted;
  pendingLevels.set(id, { volume, muted });
  drawVolumes();
  if (!pending) void sendLevel(id);
}

async function sendLevel(id) {
  message();
  try {
    // Keep at most one request in flight per room while an arrow is held.
    while (pendingLevels.has(id)) {
      const target = pendingLevels.get(id);
      const before = state.speakers.find((item) => item.id === id);
      if (!before?.available || !state.settings.selected.includes(id)) break;
      const patch = {};
      if (target.volume !== before.volume) patch.volume = target.volume;
      if (target.muted !== before.muted) patch.mute = target.muted;
      if (Object.keys(patch).length === 0) break;
      const room = await request("speakers/" + encodeURIComponent(id), "PATCH", patch);
      revision++;
      const current = state.speakers.find((item) => item.id === id);
      if (current) Object.assign(current, room);
      if (target === pendingLevels.get(id)) break;
    }
  } catch (error) {
    message(error.message);
  } finally {
    pendingLevels.delete(id);
    drawVolumes();
  }
}

const eqBands = [["Lo", "80 Hz"], ["Mid", "1 kHz"], ["HiMid", "3,5 kHz"], ["Hight", "8 kHz"]];
let pendingEQ;
let eqTimer;
let savingEQ = false;
const sliders = eqBands.map(([name, hz], index) => {
  const slider = document.createElement("button");
  slider.type = "button";
  slider.className = "eq-slider";
  slider.dataset.band = index;
  slider.setAttribute("role", "slider");
  slider.setAttribute("aria-orientation", "vertical");
  slider.setAttribute("aria-valuemin", "-12");
  slider.setAttribute("aria-valuemax", "12");
  slider.setAttribute("aria-label", name + " " + hz);
  slider.innerHTML = '<span class="eq-db"></span><span class="eq-rail"><span class="eq-fill"></span><span class="eq-thumb"></span></span><strong></strong><span class="eq-hz"></span>';
  slider.querySelector("strong").textContent = name;
  slider.querySelector(".eq-hz").textContent = hz;
  slider.addEventListener("click", () => adjustBand(index, 0));
  byId("eq-sliders").append(slider);
  return slider;
});

function drawEQ() {
  const eq = pendingEQ || state.settings.vinyl_eq;
  byId("eq-panel").hidden = !eq;
  if (!eq) return;
  byId("eq-panel").classList.toggle("bypass", !eq.enabled);
  byId("eq-toggle").setAttribute("aria-pressed", String(eq.enabled));
  byId("eq-toggle").textContent = eq.enabled ? "EQ på" : "EQ av";
  sliders.forEach((slider, i) => {
    const gain = eq.gains_db[i];
    const label = (gain > 0 ? "+" : "") + db.format(gain) + " dB";
    const position = 50 - gain * 100 / 24;
    slider.setAttribute("aria-valuenow", gain);
    slider.setAttribute("aria-valuetext", label);
    slider.querySelector(".eq-db").textContent = label;
    slider.querySelector(".eq-thumb").style.top = position + "%";
    const fill = slider.querySelector(".eq-fill");
    fill.style.top = Math.min(50, position) + "%";
    fill.style.height = Math.abs(position - 50) + "%";
  });
}

function editEQ(edit) {
  if (byId("connection").className !== "online") return;
  const current = pendingEQ || state.settings.vinyl_eq;
  const next = { enabled: current.enabled, gains_db: [...current.gains_db] };
  edit(next);
  pendingEQ = next;
  byId("eq-status").className = "";
  byId("eq-status").textContent = "Sparar…";
  drawEQ();
  clearTimeout(eqTimer);
  eqTimer = setTimeout(saveEQ, 250);
}

async function saveEQ() {
  if (savingEQ || !pendingEQ) return;
  savingEQ = true;
  const target = pendingEQ;
  try {
    const saved = await request("vinyl-eq", "PUT", target);
    revision++;
    state.settings.vinyl_eq = saved;
    if (pendingEQ === target) {
      pendingEQ = undefined;
      byId("eq-status").textContent = "";
    }
  } catch (error) {
    if (pendingEQ === target) {
      pendingEQ = undefined;
      byId("eq-status").className = "error";
      byId("eq-status").textContent = "Kunde inte spara EQ";
    }
  } finally {
    savingEQ = false;
    drawEQ();
    if (pendingEQ) void saveEQ();
  }
}

function adjustBand(index, step) {
  editEQ((eq) => {
    eq.gains_db[index] = step ? Math.max(-12, Math.min(12, eq.gains_db[index] + step)) : 0;
    if (step) eq.enabled = true;
  });
}

byId("eq-toggle").addEventListener("click", () => editEQ((eq) => { eq.enabled = !eq.enabled; }));
byId("eq-reset").addEventListener("click", () => editEQ((eq) => eq.gains_db.fill(0)));

function paint() {
  const { status, settings } = state;
  const opening = byId("dashboard").hidden;
  byId("dashboard").hidden = false;
  byId("connection").textContent = "Ansluten";
  byId("connection").className = "online";
  byId("signal").className = status.signal ? "present" : "";
  byId("signal").textContent = status.signal ? "Signal detekterad" :
    status.input_error ? "Ingen ljudingång" : "Väntar på signal";
  byId("format").textContent = db.format(settings.audio.sample_rate / 1000) + " kHz · Stereo";
  const peak = Math.max(...status.meters.map((channel) => channel.peak));
  byId("level").textContent = (peak > -96 ? db.format(peak) : "−∞") + " dBFS";
  status.meters.forEach((meter, index) => {
    const { bars, segments } = meters[index];
    const count = Math.ceil((meter.peak - floor) * segmentCount / -floor);
    bars.setAttribute("aria-valuenow", String(Math.max(floor, Math.min(0, Math.round(meter.peak)))));
    bars.classList.toggle("clip", meter.clipping);
    segments.forEach((bar, i) => bar.classList.toggle("on", i < count));
  });
  const sonos = byId("sonos-play");
  const alertButton = byId("end-alert");
  alertButton.hidden = typeof settings.end_alert !== "boolean";
  alertButton.setAttribute("aria-pressed", String(settings.end_alert));
  byId("alert-state").textContent = settings.end_alert ? "På" : "Av";
  byId("alert-detail").textContent = settings.end_alert && status.next_beep_seconds != null &&
    status.next_beep_seconds <= 50 ? "Nästa tre pip om " + status.next_beep_seconds + " s" :
    "Efter 1 min · sedan var 30:e sekund";
  sonos.disabled = !settings.selected.length && !status.desired;
  sonos.textContent = status.desired ? "Stoppa streaming" : "Starta Sonos";
  const blocked = ["Sonos is already in use", "Playback changed on Sonos", "Paused on Sonos"];
  const interrupted = state.speakers.filter((room) => settings.selected.includes(room.id) &&
    blocked.includes(status.notes[room.coordinator]));
  const resume = byId("resume");
  if (!interrupted.length && document.activeElement === resume) sonos.focus();
  resume.hidden = !interrupted.length;
  const note = Object.values(status.notes)[0];
  const notes = {
    "Sonos is already in use": "Sonos spelar redan något annat.",
    "Speaker unavailable": "Högtalaren är inte tillgänglig.",
    "Sonos group changed": "Uppdaterar Sonos-gruppen…",
    "Paused on Sonos": "Pausad i Sonos.",
    "Playback changed on Sonos": "Uppspelningen ändrades i Sonos.",
  };
  if (interrupted.length) {
    byId("playback").textContent = "Vinyl pausad i " + interrupted.map((room) => room.name).join(", ");
  } else {
    byId("playback").textContent = status.active.length ? "Spelar på Sonos" :
      notes[note] || (status.desired ? (status.stream_ready ? "Väntar på högtalare" : "Väntar på ljudström") :
        settings.selected.length ? "Redo för Sonos" : "Välj ett Sonos-rum");
  }
  if (status.player_off && playingTV) stopAudio();
  paintAudio();
  drawRooms();
  drawVolumes();
  drawEQ();
  if (opening) document.querySelector("#dashboard button:enabled")?.focus();
}

async function refresh() {
  if (fetching || changing || document.hidden) return;
  fetching = true;
  const started = revision;
  try {
    const snapshot = await request("state");
    if (changing || started !== revision) return;
    state = snapshot;
    if (byId("connection").className !== "online") message();
    paint();
  } catch (error) {
    if (error.unauthorized) message(error.message);
    byId("connection").textContent = error.unauthorized ? "Frånkopplad" : "Pi:n svarar inte";
    byId("connection").className = "";
    byId("sonos-play").disabled = true;
  } finally {
    fetching = false;
  }
}

async function change(path, method, data) {
  if (changing) return;
  changing = true;
  message();
  try {
    await request(path, method, data);
    revision++;
  } catch (error) {
    message(error.message);
  } finally {
    changing = false;
    await refresh();
  }
}

function paintAudio() {
  const button = byId("tv-play");
  button.textContent = playingTV ? "Stoppa TV-ljud" : "Spela på TV";
  button.disabled = !playingTV && (!state?.status.stream_ready || state.status.player_off);
}

function stopAudio() {
  playingTV = false;
  clearTimeout(audioTimeout);
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  paintAudio();
}

function audioFailed() {
  if (!playingTV) return;
  stopAudio();
  message("TV:n kunde inte spela den lokala ljudströmmen.");
}

byId("sonos-play").addEventListener("click", () => change("playback", "POST", { start: !state.status.desired }));
byId("resume").addEventListener("click", () => change("playback", "POST", { start: true }));
byId("end-alert").addEventListener("click", () => change("end-alert", "PUT", { enabled: !state.settings.end_alert }));
byId("tv-play").addEventListener("click", () => {
  message();
  if (playingTV) {
    stopAudio();
    return;
  }
  playingTV = true;
  paintAudio();
  audio.src = serverOrigin + "/vinyl.mp3";
  audioTimeout = setTimeout(audioFailed, 12000);
  audio.play().catch(audioFailed);
});
audio.addEventListener("playing", () => clearTimeout(audioTimeout));
audio.addEventListener("error", audioFailed);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) void saveEQ();
  if (document.hidden && playingTV) stopAudio();
  if (!document.hidden) void refresh();
});

const directions = { 37: [-1, 0], 38: [0, -1], 39: [1, 0], 40: [0, 1] };
document.addEventListener("keydown", (event) => {
  const active = document.activeElement;
  if (event.keyCode === 10009 || event.key === "Escape") {
    event.preventDefault();
    if (active.dataset.band !== undefined) byId("eq-toggle").focus();
    else if (active.dataset.volume || active.closest("#eq-panel")) document.querySelector(".actions button:enabled")?.focus();
    else if (playingTV) stopAudio();
    else if (typeof tizen !== "undefined") tizen.application.getCurrentApplication().exit();
    return;
  }
  if ((event.key === "Enter" || event.keyCode === 13) && active.tagName === "BUTTON") {
    event.preventDefault();
    if (!event.repeat) active.click();
    return;
  }
  const direction = directions[event.keyCode];
  if (!direction) return;
  if (active.dataset.band !== undefined) {
    event.preventDefault();
    const index = Number(active.dataset.band);
    if (direction[1]) adjustBand(index, -direction[1] * 0.5);
    else (sliders[index + direction[0]] || byId(direction[0] < 0 ? "eq-toggle" : "eq-reset")).focus();
    return;
  }
  if (direction[1] === 1 && active.closest("#eq-panel")) {
    event.preventDefault();
    sliders[active.id === "eq-toggle" ? 0 : 3].focus();
    return;
  }
  if (active.dataset.volume && direction[0]) {
    event.preventDefault();
    adjustLevel(active.dataset.volume, direction[0]);
    return;
  }
  const buttons = [...document.querySelectorAll("button:enabled")].filter((item) => item.offsetWidth);
  if (!buttons.length) return;
  event.preventDefault();
  if (!buttons.includes(active)) {
    buttons[0].focus();
    return;
  }
  const from = active.getBoundingClientRect();
  let best = Infinity;
  let next;
  for (const candidate of buttons) {
    const to = candidate.getBoundingClientRect();
    const dx = (to.left + to.right - from.left - from.right) / 2;
    const dy = (to.top + to.bottom - from.top - from.bottom) / 2;
    const forward = dx * direction[0] + dy * direction[1];
    if (forward <= 1) continue;
    const across = Math.abs(dx * direction[1] + dy * direction[0]);
    const score = forward + 3 * across;
    if (score < best) {
      best = score;
      next = candidate;
    }
  }
  next?.focus();
});

localStorage.removeItem("turntablestreamer-tv-password");
void refresh();
setInterval(refresh, 1200);
