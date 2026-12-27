const tg = window.Telegram && window.Telegram.WebApp;
if (tg) { tg.ready(); tg.expand(); }
const $ = (selector) => document.querySelector(selector);
let events = [];
let holders = [];
let holderIndexStatus = {};
let watches = [];
let collections = [];
let collectionMode = "all";
let selectedCollections = new Set();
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
  return /^(?:-?\d+:)?[a-f0-9]{64}$/i.test(String(value || "").trim());
}

function renderEvents() {
  const list = events.filter((item) => filter === "all" || eventKind(item) === filter);
  const eventCount = $("#eventCount");
  if (eventCount) eventCount.textContent = String(events.length);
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

function renderHolders() {
  const groups = new Map();
  const search = ($("#holderSearch").value || "").trim().toLowerCase();
  const filteredHolders = search
    ? holders.filter((item) => [
        item.username, item.gift_name, item.collection_name,
        item.model_name, item.model_rarity, item.backdrop_name
      ].some((value) => String(value || "").toLowerCase().includes(search)))
    : holders;
  filteredHolders.forEach((item) => {
    const key = String(item.username || "").toLowerCase();
    if (!key) return;
    if (!groups.has(key)) {
      groups.set(key, {
        username: item.username,
        link: item.owner_link || ("https://t.me/" + item.username),
        gifts: []
      });
    }
    groups.get(key).gifts.push(item);
  });

  const profiles = Array.from(groups.values());
  $("#holderCount").textContent = String(profiles.length);
  const status = holderIndexStatus || {};
  $("#holderProgress").textContent =
    "Проиндексировано подарков: " + Number(status.indexed_items || 0) +
    " · Проверено кошельков: " + Number(status.wallets_checked || 0) +
    " из " + Number(status.unique_wallets || 0) +
    " · Ожидают проверки: " + Number(status.wallets_pending || 0);
  if (!profiles.length) {
    $("#holders").innerHTML = search
      ? '<div class="empty">По этому запросу ничего не найдено.</div>'
      : '<div class="empty">Пока нет найденных Telegram-профилей с выбранными подарками.<br>' +
        '<span>Сканер постепенно проверяет коллекции. Первые совпадения появятся после индексации NFT и поиска публичных TON DNS-привязок.</span></div>';
    return;
  }

  $("#holders").innerHTML = profiles.map((profile) => {
    const gifts = profile.gifts.map((item) => {
      const image = /^https:\/\//i.test(String(item.image_url || ""))
        ? '<img class="gift-image" src="' + esc(item.image_url) + '" alt="" loading="lazy">'
        : '<div class="gift-image placeholder">🎁</div>';
      const traits = [];
      if (item.model_name) traits.push("Модель: " + item.model_name);
      if (item.model_rarity) traits.push("Редкость: " + item.model_rarity);
      if (item.backdrop_name) traits.push("Фон: " + item.backdrop_name);
      const detail = traits.length
        ? '<small class="gift-traits">' + esc(traits.join(" · ")) + '</small>'
        : "";
      const nftUrl = "https://tonviewer.com/" + encodeURIComponent(item.nft_address || "");
      return '<div class="holder-gift">' + image +
        '<div class="gift-info"><b>' + esc(item.gift_name || item.collection_name || "Telegram Gift") +
        '</b><small>' + esc(item.collection_name || "Telegram Gifts") +
        (item.item_index ? " · #" + esc(item.item_index) : "") + '</small>' + detail +
        '<a href="' + esc(nftUrl) + '" target="_blank" rel="noopener">Открыть подарок ↗</a></div></div>';
    }).join("");

    return '<article class="holder-card"><div class="holder-head"><div><b>@' +
      esc(profile.username) + '</b><small>' + profile.gifts.length + ' ' +
      (profile.gifts.length === 1 ? 'подарок' : 'подарков') +
      '</small></div><a href="' + esc(profile.link) +
      '" target="_blank" rel="noopener">Открыть профиль ↗</a></div>' +
      '<div class="holder-gifts">' + gifts + '</div></article>';
  }).join("");
}

function renderCollectionPicker() {
  const picker = $("#collectionPicker");
  picker.hidden = collectionMode !== "selected";
  document.querySelectorAll('input[name="giftMode"]').forEach((input) => {
    input.checked = input.value === collectionMode;
  });
  $("#selectedCount").textContent = "Выбрано: " + selectedCollections.size;
  if (collectionMode !== "selected") return;

  const query = $("#collectionSearch").value.trim().toLowerCase();
  const shown = collections.filter((item) => item.name.toLowerCase().includes(query));
  if (!shown.length) {
    $("#collectionList").innerHTML = '<div class="empty">Ничего не найдено.</div>';
    return;
  }
  $("#collectionList").innerHTML = shown.map((item) =>
    '<label class="collection-option"><input type="checkbox" data-collection="' +
      esc(item.address) + '"' + (selectedCollections.has(item.address.toLowerCase()) ? " checked" : "") +
      '><span>' + esc(item.name) + '</span></label>'
  ).join("");
  document.querySelectorAll("[data-collection]").forEach((input) => {
    input.onchange = () => {
      const address = input.dataset.collection.toLowerCase();
      if (input.checked) selectedCollections.add(address);
      else selectedCollections.delete(address);
      $("#selectedCount").textContent = "Выбрано: " + selectedCollections.size;
    };
  });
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
    holders = data.holders || [];
    holderIndexStatus = data.holder_index_status || {};
    watches = data.watches || [];
    collections = data.collections || [];
    collectionMode = data.settings.collection_mode || "all";
    selectedCollections = new Set((data.settings.collection_addresses || []).map((value) => value.toLowerCase()));
    $("#enabled").checked = data.settings.enabled;
    $("#eventTypes").value = data.settings.event_types;
    renderEvents();
    renderHolders();
    renderWatches();
    renderCollectionPicker();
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
$("#holderSearch").oninput = renderHolders;
document.querySelectorAll('input[name="giftMode"]').forEach((input) => {
  input.onchange = () => {
    collectionMode = input.value;
    renderCollectionPicker();
  };
});
$("#collectionSearch").oninput = renderCollectionPicker;
$("#selectAll").onclick = () => {
  const query = $("#collectionSearch").value.trim().toLowerCase();
  collections.filter((item) => item.name.toLowerCase().includes(query))
    .forEach((item) => selectedCollections.add(item.address.toLowerCase()));
  renderCollectionPicker();
};
$("#clearAll").onclick = () => {
  selectedCollections.clear();
  renderCollectionPicker();
};
$("#saveGiftPrefs").onclick = async () => {
  if (collectionMode === "selected" && selectedCollections.size === 0) {
    if (tg) tg.showAlert("Выбери хотя бы одну коллекцию.");
    else alert("Выбери хотя бы одну коллекцию.");
    return;
  }
  const button = $("#saveGiftPrefs");
  button.disabled = true;
  try {
    const response = await fetch("/api/collection-preferences", {
      method: "PUT",
      headers: Object.assign({}, auth(), { "Content-Type": "application/json" }),
      body: JSON.stringify({
        mode: collectionMode,
        collection_addresses: Array.from(selectedCollections)
      })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Не удалось сохранить выбор");
    collectionMode = data.settings.collection_mode;
    selectedCollections = new Set((data.settings.collection_addresses || []).map((value) => value.toLowerCase()));
    $("#giftPrefsStatus").textContent = "Выбор подарков сохранён";
    renderCollectionPicker();
    await load();
  } catch (error) {
    $("#giftPrefsStatus").textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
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
