"use strict";

const byId = (id) => document.getElementById(id);
const audio = byId("audio");
const segmentCount = 22;
const floor = -54;
const db = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 1 });
let state;
let fetching = false;
let changing = false;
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
    room.id, room.name, room.model, room.available,
    state.settings.selected.includes(room.id), state.status.active.includes(room.id),
  ]));
  if (signature === root.dataset.signature) return;
  root.dataset.signature = signature;
  const options = state.speakers.map((room) => {
    const selected = state.settings.selected.includes(room.id);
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
    button.append(detail);
    button.addEventListener("click", () => change("destinations", "PUT", {
      selected: selected ? state.settings.selected.filter((id) => id !== room.id) :
        [...state.settings.selected, room.id],
    }));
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
  sonos.disabled = !settings.selected.length && !status.desired;
  sonos.textContent = status.desired ? "Stoppa streaming" : "Starta Sonos";
  const note = Object.values(status.notes)[0];
  const notes = {
    "Sonos is already in use": "Sonos spelar redan något annat.",
    "Speaker unavailable": "Högtalaren är inte tillgänglig.",
    "Select every room in this Sonos group": "Välj alla rum i Sonos-gruppen.",
    "Paused on Sonos": "Pausad i Sonos.",
    "Playback changed on Sonos": "Uppspelningen ändrades i Sonos.",
  };
  byId("playback").textContent = status.active.length ? "Spelar på Sonos" :
    notes[note] || (status.desired ? (status.stream_ready ? "Väntar på högtalare" : "Väntar på ljudström") :
      settings.selected.length ? "Redo för Sonos" : "Välj ett Sonos-rum");
  paintAudio();
  drawRooms();
  if (opening) document.querySelector("#dashboard button:enabled")?.focus();
}

async function refresh() {
  if (fetching || changing || document.hidden) return;
  fetching = true;
  try {
    const snapshot = await request("state");
    if (changing) return;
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
  button.disabled = !playingTV && !state?.status.stream_ready;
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
  if (document.hidden && playingTV) stopAudio();
  if (!document.hidden) void refresh();
});

const directions = { 37: [-1, 0], 38: [0, -1], 39: [1, 0], 40: [0, 1] };
document.addEventListener("keydown", (event) => {
  const active = document.activeElement;
  if (event.keyCode === 10009 || event.key === "Escape") {
    event.preventDefault();
    if (playingTV) stopAudio();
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
