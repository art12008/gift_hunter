const tg = window.Telegram && window.Telegram.WebApp;
if (tg) { tg.ready(); tg.expand(); }
const $ = (selector) => document.querySelector(selector);
let events = [];
let watches = [];
let filter = "all";

function auth() {
  return { Authorization: "tma " + (tg ? tg.initData : "") };
}

function esc(value) {
  return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char];
  });
}

function eventKind(item) {
  return item.event_type === "telegram_unique_gift" ? "unique" : "transfer";
}

function isWalletAddress(value) {
  return /^(?:-?\\d+:)?[a-f0-9]{64}$/i.test(String(value || "").trim());
}

function renderEvents() {
  const list = events.filter((item) => filter === "all" || eventKind(item) === filter);
  $("#eventCount").textContent = String(events.length);
  if (!list.length) {
    $("#events").innerHTML = '<div class="empty">Подходящих событий пока нет.</div>';
    return;
  }
  $("#events").innerHTML = list.map((item) => {
    const unique = eventKind(item) === "unique";
    const label = unique ? "NEW COLLECTIBLE" : "TELEGRAM GIFT";
    let title = item.name || "Telegram Gift";
    if (/^TON NFT/i.test(title)) title = "Telegram Gift · NFT";
    let collection = item.collection || "";
    if (isWalletAddress(collection)) collection = "Telegram Gift";
    const meta = collection && collection !== title
      ? '<div class="event-meta"><span>◈ ' + esc(collection) + "</span></div>"
      : "";

    let owner = String(item.owner || "");
    let ownerUrl = String(item.owner_link || "");
    let ownerAction = String(item.owner_link_text || "");
    if (isWalletAddress(owner)) {
      ownerUrl = ownerUrl || ("https://tonviewer.com/" + encodeURIComponent(owner));
      ownerAction = ownerAction || "Открыть кошелёк";
      owner = "Публичный профиль не найден";
    }
    if (!owner) owner = "Неизвестный владелец";
    const ownerLink = ownerUrl
      ? '<a class="owner-link" href="' + esc(ownerUrl) + '" target="_blank" rel="noopener">' +
        esc(ownerAction || "Открыть профиль") + ' ↗</a>'
      : "";
    const nftLink = item.link
      ? '<a class="nft-link" href="' + esc(item.link) + '" target="_blank" rel="noopener">Открыть подарок ↗</a>'
      : "";
    return '<article class="event"><div class="event-top"><div class="event-name">' +
      esc(title) +
      '</div><span class="event-type' + (unique ? " unique" : "") + '">' +
      label + '</span></div>' + meta +
      '<div class="event-owner"><span>Владелец: <b>' + esc(owner) +
      '</b></span>' + ownerLink + '</div>' +
      '<div class="event-actions">' + nftLink + '</div>' +
      '<small class="event-date">' + esc(item.created_at || "") +
      "</small></article>";
  }).join("");
}

function renderWatches() {
  if (!watches.length) {
    $("#watchlist").innerHTML = '<div class="empty">Пока нет отслеживаемых профилей.</div>';
    return;
  }
  $("#watchlist").innerHTML = watches.map((watch) => {
    const key = watch.target_type + ":" + watch.target_value;
    const label = watch.target_type === "user" ? "Telegram user ID" : "Публичный канал";
    return '<div class="watch-item"><div><b>' + esc(watch.target_value) +
      "</b><small>" + label + '</small></div><button data-remove="' +
      esc(key) + '" aria-label="Удалить">×</button></div>';
  }).join("");
  document.querySelectorAll("[data-remove]").forEach((button) => {
    button.onclick = () => removeWatch(button.dataset.remove);
  });
}

async function load() {
  try {
    const response = await fetch("/api/dashboard", { headers: auth() });
    if (!response.ok) throw new Error("Открой Mini App через Telegram");
    const data = await response.json();
    events = data.events || [];
    watches = data.watches || [];
    $("#enabled").checked = data.settings.enabled;
    $("#eventTypes").value = data.settings.event_types;
    renderEvents();
    renderWatches();
  } catch (error) {
    $("#events").innerHTML = '<div class="empty">' + esc(error.message) +
      "<br><span>Mini App должен быть открыт из бота.</span></div>";
  }
}

async function addWatch(type, value) {
  const response = await fetch("/api/watches", {
    method: "POST",
    headers: Object.assign({}, auth(), { "Content-Type": "application/json" }),
    body: JSON.stringify({ target_type: type, target_value: value })
  });
  const data = await response.json();
  if (!response.ok) {
    if (tg) tg.showAlert(data.detail || "Не удалось добавить цель");
    return;
  }
  watches = data.watches || [];
  renderWatches();
  if (type === "user") $("#userId").value = "";
  else $("#channelName").value = "";
}

async function removeWatch(key) {
  const parts = key.split(":");
  const type = parts.shift();
  const value = parts.join(":");
  const url = "/api/watches?target_type=" + encodeURIComponent(type) +
    "&target_value=" + encodeURIComponent(value);
  const response = await fetch(url, { method: "DELETE", headers: auth() });
  const data = await response.json();
  if (response.ok) {
    watches = data.watches || [];
    renderWatches();
  }
}

document.querySelectorAll(".tab").forEach((button) => {
  button.onclick = () => {
    document.querySelectorAll(".tab,.panel").forEach((item) => item.classList.remove("active"));
    button.classList.add("active");
    $("#" + button.dataset.tab).classList.add("active");
  };
});

document.querySelectorAll(".chip").forEach((button) => {
  button.onclick = () => {
    document.querySelectorAll(".chip").forEach((item) => item.classList.remove("selected"));
    button.classList.add("selected");
    filter = button.dataset.filter;
    renderEvents();
  };
});

$("#refresh").onclick = load;
$("#save").onclick = async () => {
  const response = await fetch("/api/settings", {
    method: "PUT",
    headers: Object.assign({}, auth(), { "Content-Type": "application/json" }),
    body: JSON.stringify({
      enabled: $("#enabled").checked,
      event_types: $("#eventTypes").value
    })
  });
  $("#saveStatus").textContent = response.ok
    ? "Настройки сохранены"
    : "Не удалось сохранить настройки";
};
$("#addUser").onclick = () => addWatch("user", $("#userId").value.trim());
$("#addChannel").onclick = () => addWatch("chat", $("#channelName").value.trim());
load();
setInterval(load, 30000);
