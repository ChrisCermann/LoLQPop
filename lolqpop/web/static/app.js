"use strict";

// --- constants ---------------------------------------------------------

const GAMEFLOW_LABELS = {
  None: "Startbildschirm",
  Lobby: "Lobby",
  Matchmaking: "In der Warteschlange",
  CheckedIntoTournament: "Clash",
  ReadyCheck: "Match gefunden",
  ChampSelect: "Champion-Auswahl",
  GameStart: "Spiel startet",
  InProgress: "Im Spiel",
  Reconnect: "Reconnect nötig",
  WaitingForStats: "Warte auf Statistiken",
  PreEndOfGame: "Spielende",
  EndOfGame: "Spielende",
  FailedToLaunch: "Spielstart fehlgeschlagen",
  TerminatedInError: "Fehler",
};

const IDLE_TEXT = {
  None: ["", "Bereit", "Erstelle eine Lobby – hier oder im Client. Bei einem Match bekommst du eine Push-Nachricht."],
  Lobby: ["👥", "In der Lobby", "Starte die Suche im Client."],
  Matchmaking: ["🔎", "Suche läuft …", "Sobald ein Match gefunden wird, erscheint hier der Annehmen-Button."],
  GameStart: ["⚔️", "Spiel startet", "Viel Erfolg!"],
  InProgress: ["⚔️", "Im Spiel", "Viel Erfolg!"],
  WaitingForStats: ["📊", "Warte auf Statistiken", ""],
  PreEndOfGame: ["🏁", "Spielende", ""],
  EndOfGame: ["🏁", "Spielende", "Zurück in die Lobby, um weiterzuspielen."],
  Reconnect: ["🔌", "Reconnect nötig", "Am PC im Client auf „Erneut verbinden“ klicken."],
};

const POSITIONS = { top: "Top", jungle: "Jungle", middle: "Mid", bottom: "Bot", utility: "Support" };

const LOBBY_POSITIONS = { ...POSITIONS, fill: "Fill" };

const CS_PHASES = { PLANNING: "Planung", BAN_PICK: "Bann & Pick", FINALIZATION: "Finale Phase", GAME_STARTING: "Spiel startet" };

// --- helpers -----------------------------------------------------------

const $ = (id) => document.getElementById(id);
const asset = (path) => "/api/asset?path=" + encodeURIComponent(path);
const champIcon = (id) => asset(`/lol-game-data/assets/v1/champion-icons/${id}.png`);

function fmtTime(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function show(viewId) {
  for (const v of document.querySelectorAll(".view")) v.classList.toggle("hidden", v.id !== viewId);
}

let toastTimer = null;
function toast(message, kind = "error") {
  const el = $("toast");
  el.textContent = message;
  el.className = "toast" + (kind === "info" ? " info" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 4000);
}

// --- app state -----------------------------------------------------------

const app = {
  ws: null,
  online: false,
  state: null,
  stateAt: 0, // performance.now() when the state arrived
  gameData: null,
  gameDataVersion: -1,
  champsById: new Map(),
  spellsById: new Map(),
  gridButtons: new Map(), // champion id -> button
  selected: 0, // locally selected champion (optimistic)
  selectedFor: null, // action id the selection belongs to
  onlyAvailable: true,
  sheetSlot: 0,
  nextId: 1,
  pending: new Map(),
  lastReadyActive: false,
  lastChampActive: false,
  rendered: false, // a connected state was shown before (no opening animation when joining midway)
  lastLocked: null,
  role: "", // role filter of the champion grid, "" = all
  swapCell: null, // teammate whose swap sheet is open
  chatSeen: new Set(), // ids of chat messages already seen
  swapSeen: new Set(), // incoming swap requests already announced (vibration)
  eogClosed: null, // game id whose result screen was closed
  tab: "pick", // champ select tab: pick | teams | runes
  runesOpen: false, // rune view outside of champ select
};

// --- WebSocket ------------------------------------------------------------

let retryDelay = 500;
let retryTimer = null;

function connect() {
  if (app.ws) return;
  clearTimeout(retryTimer);
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  app.ws = ws;

  ws.onopen = () => {
    app.online = true;
    retryDelay = 500;
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "state") onState(msg);
    else if (msg.type === "result") onResult(msg);
  };
  ws.onclose = (ev) => {
    app.online = false;
    app.ws = null;
    if (ev.code === 4401) {
      location.reload(); // cookie missing/invalid -> login page
      return;
    }
    render();
    retryTimer = setTimeout(connect, retryDelay);
    retryDelay = Math.min(retryDelay * 2, 5000);
  };
}

function send(feature, action, payload = {}) {
  if (!app.ws || app.ws.readyState !== WebSocket.OPEN) {
    toast("Keine Verbindung zum PC.");
    return Promise.resolve({ ok: false });
  }
  const id = app.nextId++;
  app.ws.send(JSON.stringify({ type: "action", id, feature, action, payload }));
  return new Promise((resolve) => app.pending.set(id, resolve));
}

function onResult(msg) {
  const resolve = app.pending.get(msg.id);
  app.pending.delete(msg.id);
  if (!msg.ok && msg.error) toast(msg.error);
  if (resolve) resolve(msg);
}

function onState(msg) {
  // the PC runs a new version (update installed): load the new web app
  if (app.version && msg.version && msg.version !== app.version) {
    location.reload();
    return;
  }
  app.version = msg.version;
  if (msg.version) $("app-version").textContent = "v" + msg.version;
  app.state = msg;
  app.stateAt = performance.now();
  if (msg.game_data_version !== app.gameDataVersion && msg.connection.status === "connected") {
    loadGameData(msg.game_data_version);
  }
  render();
}

async function loadGameData(version) {
  app.gameDataVersion = version;
  try {
    const resp = await fetch("/api/game-data", { cache: "no-store" });
    if (!resp.ok) throw new Error(resp.status);
    app.gameData = await resp.json();
  } catch (e) {
    app.gameDataVersion = -1; // retry with the next state
    return;
  }
  app.champsById = new Map(app.gameData.champions.map((c) => [c.id, c]));
  app.spellsById = new Map(app.gameData.spells.map((s) => [s.id, s]));
  if (window.favoritesUI) favoritesUI.reset();
  buildGrid();
  render();
}

// --- rendering ------------------------------------------------------------

// Toggle on the start screen; only the installed exe can update itself
function renderAutoUpdate(u) {
  $("auto-update-row").classList.toggle("hidden", !u.supported);
  const box = $("auto-update-toggle");
  if (!box.dataset.busy) box.checked = !!u.auto_install;
  let text = u.auto_install ? "Neue Versionen selbst installieren (nie im Spiel)" : "Nur Hinweis am PC, Installation über das Tray-Menü";
  if (u.available) {
    text = u.auto_install && u.waiting ? `Version ${u.available} wird nach dem Spiel installiert`
      : u.auto_install ? `Version ${u.available} wird installiert …` : `Version ${u.available} ist da – im Tray-Menü installieren`;
  }
  $("auto-update-text").textContent = text;
}

function render() {
  const s = app.state;
  const dot = $("conn-dot");

  if (!app.online || !s) {
    dot.className = "dot bad";
    $("phase-label").textContent = "Keine Verbindung zum PC";
    $("queue-timer").textContent = "";
    show("view-offline");
    return;
  }

  // push setup works without the League client; a match or champ select still comes first
  const busyGame = (s.features.ready_check || {}).active || (s.features.champ_select || {}).active;
  if (app.reportOpen && !busyGame) {
    show("view-report");
    return;
  }
  if (app.pushOpen && !busyGame) {
    show("view-push");
    window.pushUI && pushUI.renderPush();
    return;
  }

  const conn = s.connection.status;
  if (conn !== "connected") {
    dot.className = "dot wait";
    $("phase-label").textContent = s.connection.message;
    $("queue-timer").textContent = "";
    $("waiting-title").textContent = s.connection.message;
    show("view-waiting");
    return;
  }

  dot.className = "dot ok";
  const f = s.features;
  const flow = f.gameflow || {};
  const queue = flow.queue_name ? ` · ${flow.queue_name}` : "";
  $("phase-label").textContent = (GAMEFLOW_LABELS[flow.phase] || flow.phase || "Verbunden") + queue;

  if (f.ready_check && f.ready_check.active) {
    renderReady(f.ready_check);
    show("view-ready");
  } else if (f.champ_select && f.champ_select.active) {
    if (!app.lastChampActive) {
      startChampSelect();
      if (app.rendered) fx.champSelect();
    }
    renderChamp(f.champ_select);
    show("view-champ");
    if (app.tab === "runes") window.runesUI && runesUI.mount($("tab-runes"));
  } else if (app.runesOpen) {
    show("view-runes");
    window.runesUI && runesUI.mount($("runes-home"));
  } else if (app.favsOpen) {
    show("view-favs");
    window.favoritesUI && favoritesUI.renderFavs();
  } else if (f.end_of_game && f.end_of_game.active && app.eogClosed !== f.end_of_game.game_id) {
    renderEndOfGame(f.end_of_game);
    show("view-eog");
  } else if (f.lobby && f.lobby.active && (flow.phase === "Lobby" || flow.phase === "Matchmaking")) {
    renderLobby(f.lobby, flow);
    show("view-lobby");
  } else {
    const [icon, title, text] = IDLE_TEXT[flow.phase] || ["🎮", GAMEFLOW_LABELS[flow.phase] || "Verbunden", ""];
    setHtml($("idle-icon"), icon || '<img class="emblem" src="/static/icons/icon.svg" alt="">');
    $("idle-title").textContent = title;
    $("idle-text").textContent = text;
    show("view-idle");
  }

  app.lastChampActive = !!(f.champ_select && f.champ_select.active);
  const readyActive = !!(f.ready_check && f.ready_check.active);
  if (readyActive || app.lastChampActive) fx.endSplash(); // nothing in front of what is urgent
  if (readyActive && !app.lastReadyActive && navigator.vibrate) navigator.vibrate([300, 150, 300]);
  app.lastReadyActive = readyActive;
  app.rendered = true;
  document.querySelector(".topbar").classList.toggle("searching", flow.phase === "Matchmaking");

  const autoAccept = !!(f.ready_check && f.ready_check.auto_accept);
  for (const box of document.querySelectorAll(".auto-accept-toggle")) {
    if (!box.dataset.busy) box.checked = autoAccept;
  }
  renderAutoUpdate(f.update || {});

  if (window.runesUI) runesUI.update();
  if (window.lobbyUI) lobbyUI.update(f.lobby || {}, flow);
  updateSwapSheet(f.champ_select);
  tick();
}

function renderReady(rc) {
  const accepted = rc.player_response === "Accepted";
  const declined = rc.player_response === "Declined";
  const acceptBtn = $("btn-accept");
  acceptBtn.textContent = accepted ? "✓ Angenommen" : "Annehmen";
  acceptBtn.classList.toggle("done", accepted);
  $("view-ready").classList.toggle("accepted", accepted);
  acceptBtn.disabled = accepted;
  $("btn-decline").disabled = declined;
  $("ready-status").textContent = accepted
    ? "Warte auf die anderen Spieler …"
    : declined
      ? "Abgelehnt"
      : rc.auto_accept
        ? "Auto-Accept ist an – wird gleich angenommen."
        : "";
}

// Compact teams in the sticky header of the pick tab
function stripSlot(p, ally) {
  const pos = POSITIONS[p.position] || "";
  const img = p.champion_id ? `<img src="${champIcon(p.champion_id)}" alt="">` : "";
  const canSwap = Object.values(p.swaps || {}).includes("available");
  const cls = ["ss", p.acting && "acting", p.is_me && "me", p.locked && "locked", p.intent && "intent", canSwap && "can-swap"]
    .filter(Boolean)
    .join(" ");
  // their ban sits above the player who made it; the place is kept free until then
  const ban = p.ban_id
    ? `<span class="ss-ban"><img src="${champIcon(p.ban_id)}" alt="Gebannt: ${escapeHtml((app.champsById.get(p.ban_id) || {}).name || "")}"></span>`
    : '<span class="ss-ban"></span>';
  const tag = ally && !p.is_me ? `button type="button" data-cell="${p.cell_id}"` : "div";
  return `<div class="ss-col">${ban}<${tag} class="${cls}" title="${escapeHtml(p.name || "")}">${img}<span>${p.is_me ? "Du" : escapeHtml(pos)}</span></${tag.split(" ")[0]}></div>`;
}

function renderTeamStrip(cs) {
  setHtml($("strip-ally"), cs.my_team.map((p) => stripSlot(p, true)).join(""));
  setHtml($("strip-enemy"), cs.their_team.map((p) => stripSlot(p, false)).join(""));
  $("strip-enemy").classList.toggle("hidden", !cs.their_team.length); // ARAM: no enemy info
  $("team-strip").classList.toggle("no-bans", cs.bench.enabled || cs.bench.picking);
  $("team-strip").classList.toggle("hidden", app.tab !== "pick");
}

// --- lobby ---------------------------------------------------------------------

function lobbyMemberHtml(m, showPositions, manage = false) {
  if (m.bot) {
    const champ = app.champsById.get(m.bot_champion_id);
    const icon = m.bot_champion_id ? `<img src="${champIcon(m.bot_champion_id)}" alt="">` : `<div class="lm-noicon"></div>`;
    return `<div class="lobby-member bot">${icon}<div class="lm-text"><div class="lm-name">🤖 ${escapeHtml(champ ? champ.name : "Bot")}</div>
      <div class="muted small">Bot</div></div></div>`;
  }
  const icon = m.icon ? `<img src="${asset(m.icon)}" alt="">` : `<div class="lm-noicon"></div>`;
  const pos = showPositions ? m.positions.map((p) => LOBBY_POSITIONS[p] || p).join(" / ") : "";
  // as leader: a menu per member (leader, invite rights, kick)
  const menu = manage && !m.me && m.summoner_id
    ? `<button type="button" class="lm-menu" data-member="${m.summoner_id}" aria-label="Spieler verwalten">⋯</button>`
    : "";
  return `<div class="lobby-member${m.me ? " me" : ""}">${icon}
    <div class="lm-text"><div class="lm-name">${m.leader ? "👑 " : ""}${escapeHtml(m.me ? `${m.name || "Du"} (Du)` : m.name || "Mitspieler")}</div>
    <div class="muted small">${escapeHtml(pos)}</div></div>${menu}</div>`;
}

// Free slot: tapping it opens the invite dialog when I may invite
function freeSlot(canInvite) {
  return canInvite
    ? '<button type="button" class="lobby-member empty invite-slot" data-invite-slot>＋ Freier Platz – einladen</button>'
    : '<div class="lobby-member empty">Freier Platz</div>';
}

// Custom game: both teams with free slots, then spectators
function customTeamsHtml(custom, canInvite, manage) {
  const FREE_SLOT = freeSlot(canInvite);
  const size = custom.team_size || 5;
  let html = "";
  custom.teams.forEach((team, i) => {
    if (size === 1 && !team.length && i > 0) return; // practice tool alone: no empty second team
    html +=`<div class="section-title">Team ${i + 1}</div>` + team.map((m) => lobbyMemberHtml(m, false, manage)).join("");
    for (let n = team.length; n < size; n++) html += FREE_SLOT;
  });
  if (custom.spectators.length) {
    html += '<div class="section-title">Zuschauer</div>' + custom.spectators.map((m) => lobbyMemberHtml(m, false, manage)).join("");
  }
  return html;
}

function renderLobby(lobby, flow) {
  const searching = flow.phase === "Matchmaking";
  const custom = lobby.is_custom && lobby.custom;
  $("lobby-title").textContent = custom
    ? custom.name || "Benutzerdefiniert"
    : lobby.queue_name || flow.queue_name || (lobby.is_custom ? "Benutzerdefiniert" : "Lobby");
  $("lobby-count").textContent = custom ? custom.mode : lobby.size ? `${lobby.members.length}/${lobby.size}` : "";
  const canInvite = lobby.can_invite && !searching;
  const manage = lobby.is_leader && !searching;
  if (custom) setHtml($("lobby-members"), customTeamsHtml(custom, canInvite, manage));
  else {
    const members = lobby.members.map((m) => lobbyMemberHtml(m, lobby.show_positions, manage));
    for (let i = lobby.members.length; i < lobby.size; i++) members.push(freeSlot(canInvite));
    setHtml($("lobby-members"), members.join(""));
  }
  setHtml(
    $("lobby-invites"),
    lobby.invitations.length
      ? `<div class="section-title">Eingeladen</div>` +
          lobby.invitations.map((i) => `<div class="lobby-invite">✉ ${escapeHtml(i.name || "Einladung ausstehend")}</div>`).join("")
      : ""
  );
  const search = flow.search;
  $("lobby-status").textContent = searching
    ? search && search.estimated
      ? `Suche läuft … geschätzt ${fmtTime(search.estimated)}`
      : "Suche läuft …"
    : custom
      ? lobby.is_leader
        ? ""
        : "Nur der Lobby-Leiter kann das Spiel starten."
      : lobby.is_leader
        ? lobby.can_start
          ? ""
          : "Suche noch nicht möglich – sind alle Positionen gewählt?"
        : "Nur der Lobby-Leiter kann die Suche starten.";
  $("btn-search-start").classList.toggle("hidden", searching || !lobby.is_leader);
  $("btn-search-start").textContent = custom ? "Spiel starten" : "Suche starten";
  // custom games: the client checks the start itself and the error is shown
  $("btn-search-start").disabled = !custom && !lobby.can_start;
  $("btn-search-cancel").classList.toggle("hidden", !searching);
  if (window.lobbyUI) lobbyUI.renderLobbyTools(lobby, searching);
  renderChatList($("lobby-chat-messages"), "lobby", false);
  $("lobby-chat-send").disabled = ((app.state && app.state.features.chat) || {}).room !== "lobby";
}

// --- team overview tab ------------------------------------------------------

function overviewCard(p, ally, cs) {
  const champ = p.champion_id ? app.champsById.get(p.champion_id) : null;
  const pos = POSITIONS[p.position] || "";
  let status = "";
  if (p.locked) status = "Gelockt";
  else if (p.acting) status = "Wählt gerade …";
  else if (p.champion_id && p.intent) status = "Absicht";
  else if (p.champion_id) status = "Hover";
  const icon = p.champion_id
    ? `<img class="ov-champ${p.locked ? "" : " ov-soft"}" src="${champIcon(p.champion_id)}" alt="">`
    : `<div class="ov-champ ov-empty">?</div>`;
  const spells = ally
    ? [p.spell1_id, p.spell2_id]
        .map((id) => app.spellsById.get(id))
        .filter(Boolean)
        .map((sp) => `<img src="${asset(sp.icon)}" alt="">`)
        .join("")
    : "";
  const who = p.is_me ? "Du" : p.name || (ally ? "Mitspieler" : "Gegner");
  return `<div class="ov-card${p.acting ? " acting" : ""}${p.is_me ? " me" : ""}">${icon}
    <div class="ov-meta">
      <div class="ov-champ-name">${escapeHtml(champ ? champ.name : "–")}</div>
      <div class="ov-sub">${escapeHtml([pos, who, ally && p.pick_order ? `${p.pick_order}. Pick` : ""].filter(Boolean).join(" · "))}</div>
      <div class="ov-status">${status}</div>
      ${ally ? swapButtons(p) : ""}
    </div>
    <div class="ov-spells">${spells}</div></div>`;
}

// --- swap requests ---------------------------------------------------------------

// What each swap would mean for me
function swapOffer(kind, other, cs) {
  const champ = (id) => escapeHtml((app.champsById.get(id) || {}).name || "?");
  const pos = (code) => escapeHtml(POSITIONS[code] || code || "?");
  const me = cs.my_team.find((p) => p.is_me) || {};
  if (kind === "champion") return `Du bekommst ${champ(other.champion_id)} und gibst ${champ(me.champion_id)}.`;
  if (kind === "position") return `Du spielst ${pos(other.position)} statt ${pos(me.position)}.`;
  return `Du pickst als ${other.pick_order || "?"}. statt als ${me.pick_order || "?"}.`;
}

const SWAP_TITLES = { champion: "Champion tauschen", position: "Rolle tauschen", pick_order: "Pick-Reihenfolge tauschen" };
const SWAP_BLOCKED = {
  champion: "Geht, wenn beide gelockt haben und den Champion des anderen besitzen.",
  position: "Gerade nicht möglich.",
  pick_order: "Geht nur, bevor einer von euch pickt.",
};

// Tapping a teammate in the strip: all swaps with this player
function swapSheetHtml(other, cs) {
  const kinds = cs.bench.enabled || cs.bench.picking ? ["champion"] : Object.keys(SWAP_TITLES);
  return kinds
    .map((kind) => {
      const state = (other.swaps || {})[kind];
      const req = (cs.swap_requests || []).find((r) => r.kind === kind && r.cell_id === other.cell_id);
      let attrs = "disabled";
      let title = SWAP_TITLES[kind];
      let text = SWAP_BLOCKED[kind];
      if (state === "available") {
        attrs = `data-swap-request="${kind}" data-cell="${other.cell_id}"`;
        text = swapOffer(kind, other, cs);
      } else if (req) {
        const sent = req.state === "sent";
        attrs = `data-swap-action="${sent ? "cancel" : "accept"}" data-kind="${kind}" data-swap="${req.id}"`;
        title = sent ? "Anfrage zurückziehen" : "Anfrage annehmen";
        text = swapOffer(kind, other, cs);
      }
      return `<button type="button" class="list-item swap-item" ${attrs}><span><b>⇄ ${title}</b><small>${text}</small></span></button>`;
    })
    .join("");
}

function openSwapSheet(cell) {
  const cs = app.state.features.champ_select;
  const other = cs.active && cs.my_team.find((p) => p.cell_id === cell);
  if (!other) return;
  app.swapCell = cell;
  const champ = app.champsById.get(other.champion_id);
  const title = [POSITIONS[other.position], champ && champ.name, other.name].filter(Boolean).join(" · ");
  lobbyUI.openSheet("swap", title || "Mitspieler", swapSheetHtml(other, cs));
}

// Keep the open sheet current: a swap can become possible or impossible at any moment
function updateSwapSheet(cs) {
  if (!window.lobbyUI || lobbyUI.sheetMode() !== "swap") return;
  const other = cs && cs.active && cs.my_team.find((p) => p.cell_id === app.swapCell);
  if (!other) return lobbyUI.closeSheet();
  const html = swapSheetHtml(other, cs);
  const body = $("list-sheet-body");
  if (body.dataset.swap !== html) {
    body.dataset.swap = html;
    body.innerHTML = html;
  }
}

const SWAP_LABELS = { champion: "⇄ Champion", position: "⇄ Rolle", pick_order: "⇄ Pick" };
const SWAP_SENT = { champion: "Champion", position: "Rolle", pick_order: "Pick" };

// Buttons on a teammate's card: offer a swap, or withdraw my request
function swapButtons(p) {
  const swaps = p.swaps || {};
  const html = Object.keys(SWAP_LABELS)
    .map((kind) => {
      if (swaps[kind] === "available") {
        return `<button type="button" class="chip swap-chip" data-swap-request="${kind}" data-cell="${p.cell_id}">${SWAP_LABELS[kind]}</button>`;
      }
      if (swaps[kind] === "sent") return `<span class="swap-sent">${SWAP_SENT[kind]}: angefragt …</span>`;
      return "";
    })
    .join("");
  return html ? `<div class="ov-swaps">${html}</div>` : "";
}

function swapText(req, cs) {
  const other = cs.my_team.find((p) => p.cell_id === req.cell_id) || {};
  const champ = app.champsById.get(other.champion_id);
  const name = champ ? champ.name : other.name || "Mitspieler";
  const mine = app.champsById.get(cs.me.champion_id);
  const pos = (code) => POSITIONS[code] || code || "?";
  if (req.kind === "champion") {
    return req.state === "received"
      ? `<b>${escapeHtml(name)}</b> möchte tauschen: du bekommst <b>${escapeHtml(name)}</b>${mine ? `, gibst ${escapeHtml(mine.name)}` : ""}.`
      : `Champion-Tausch mit <b>${escapeHtml(name)}</b> angefragt …`;
  }
  if (req.kind === "pick_order") {
    const me = cs.my_team.find((p) => p.is_me) || {};
    return req.state === "received"
      ? `<b>${escapeHtml(name)}</b> möchte die Pick-Reihenfolge tauschen: du pickst als <b>${other.pick_order || "?"}.</b> statt als ${me.pick_order || "?"}.`
      : `Pick-Tausch mit <b>${escapeHtml(name)}</b> (${other.pick_order || "?"}. Pick) angefragt …`;
  }
  return req.state === "received"
    ? `<b>${escapeHtml(name)}</b> möchte die Rolle tauschen: du spielst <b>${escapeHtml(pos(other.position))}</b> statt ${escapeHtml(pos(cs.me.position))}.`
    : `Rollen-Tausch mit <b>${escapeHtml(name)}</b> (${escapeHtml(pos(other.position))}) angefragt …`;
}

function renderSwapBar(cs) {
  const requests = cs.swap_requests || [];
  $("swap-bar").classList.toggle("hidden", !requests.length);
  setHtml(
    $("swap-bar"),
    requests
      .map((req) => {
        const data = `data-kind="${req.kind}" data-swap="${req.id}"`;
        const buttons =
          req.state === "received"
            ? `<button type="button" class="chip swap-no" data-swap-action="decline" ${data} aria-label="Ablehnen">✕</button>
               <button type="button" class="chip active" data-swap-action="accept" ${data} aria-label="Annehmen">✓</button>`
            : `<button type="button" class="chip" data-swap-action="cancel" ${data}>Zurückziehen</button>`;
        return `<div class="swap-req ${req.state}"><span class="swap-text">⇄ ${swapText(req, cs)}</span><span class="swap-buttons">${buttons}</span></div>`;
      })
      .join("")
  );
  // vibrate once per new incoming request
  const incoming = requests.filter((r) => r.state === "received").map((r) => `${r.kind}-${r.id}`);
  if (incoming.some((key) => !app.swapSeen.has(key)) && navigator.vibrate) navigator.vibrate([150, 80, 150]);
  app.swapSeen = new Set(incoming);
}

function renderOverview(cs) {
  setHtml($("overview-ally"), cs.my_team.map((p) => overviewCard(p, true, cs)).join(""));
  setHtml($("overview-enemy"), cs.their_team.map((p) => overviewCard(p, false, cs)).join(""));
  const bans = (ids, cls) => ids.map((id) => `<img class="${cls}" src="${champIcon(id)}" alt="">`).join("");
  setHtml(
    $("overview-bans"),
    `<div class="ob-row">${bans(cs.bans.ally, "ally")}</div><span>Banns</span><div class="ob-row right">${bans(cs.bans.enemy, "enemy")}</div>`
  );
}

// Every new champ select starts on the pick tab, whatever was open last time
function startChampSelect() {
  app.runesOpen = false;
  app.favsOpen = false;
  app.pushOpen = false;
  app.reportOpen = false;
  app.chatSeen = new Set();
  app.swapSeen = new Set();
  app.lastLocked = null;
  setRole("");
  if (window.runesUI) runesUI.closeEditor();
  if (app.tab !== "pick") setTab("pick", false);
  window.scrollTo(0, 0);
}

function setTab(tab, rerender = true) {
  app.tab = tab;
  for (const btn of document.querySelectorAll(".tab")) btn.classList.toggle("active", btn.dataset.tab === tab);
  for (const name of ["pick", "teams", "runes", "chat"]) $("tab-" + name).classList.toggle("hidden", name !== tab);
  window.scrollTo(0, 0);
  if (rerender) render();
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function setHtml(el, html) {
  // avoid re-creating images (and flicker) when nothing changed
  if (el.dataset.html !== html) {
    el.innerHTML = html;
    el.dataset.html = html;
  }
}

function renderChamp(cs) {
  const me = cs.me;
  const action = me.action;
  const turn = cs.turn;

  const bench = cs.bench && cs.bench.enabled;
  const startChoice = cs.bench && cs.bench.picking; // ARAM: Mayhem suggestions
  $("cs-phase").textContent = bench ? "ARAM · Zufallschampions" : startChoice ? "ARAM · Startauswahl" : CS_PHASES[cs.phase] || cs.phase;
  const turnEl = $("cs-turn");
  let turnText;
  let turnClass = "";
  if (bench) turnText = "Tauschen oder neu würfeln";
  else if (startChoice && action) {
    turnText = "Wähle einen Vorschlag!";
    turnClass = "mine";
  } else if (startChoice) turnText = "Warte auf die Zuweisung …";
  else if (cs.phase === "FINALIZATION") turnText = "Zauber & Runen anpassen";
  else if (cs.phase === "PLANNING") turnText = "Pick-Absicht wählen";
  else if (cs.phase === "GAME_STARTING") turnText = "Gleich geht's los";
  else if (turn.mine) {
    turnText = turn.type === "ban" ? "🚫 Du bannst jetzt!" : "Du bist dran: Wählen!";
    turnClass = turn.type === "ban" ? "my-ban" : "mine";
  } else if (turn.ally) turnText = turn.type === "ban" ? "Dein Team bannt" : "Dein Team wählt";
  else if (turn.type) {
    turnText = turn.type === "ban" ? "Gegner bannt" : "Gegner wählt";
    turnClass = "enemy";
  } else turnText = "Warte …";
  turnEl.textContent = turnText;
  turnEl.className = "cs-turn " + turnClass;
  // bans in progress: the whole header turns red, my own ban gets a banner above the grid
  const banPhase = !bench && !startChoice && cs.phase !== "PLANNING" && turn.type === "ban";
  const myBan = banPhase && turn.mine;
  if (banPhase) $("cs-phase").textContent = "Bann-Phase";
  document.querySelector(".cs-head").classList.toggle("ban-phase", banPhase);
  document.querySelector(".cs-head").classList.toggle("my-ban", myBan);
  $("ban-banner").classList.toggle("hidden", !myBan);

  // my champion is in: show it once (null = first look at this champ select)
  if (me.locked && app.lastLocked === false) {
    const mine = app.champsById.get(me.champion_id);
    fx.lockIn(champIcon(me.champion_id), mine ? mine.name : "");
  }
  app.lastLocked = me.locked;

  renderTeamStrip(cs);
  renderOverview(cs);
  renderSwapBar(cs);

  // Selection: reset the local choice when the action changes, otherwise follow the server
  const actionKey = action ? action.id : me.can_set_intent ? "intent" : null;
  if (actionKey !== app.selectedFor) {
    app.selectedFor = actionKey;
    // when my pick turn starts, keep the champion chosen as intent before
    app.selected = action ? action.champion_id || (action.type === "pick" ? me.champion_id : 0) : 0;
  } else if (action && action.champion_id && !app.selectedPending) {
    app.selected = action.champion_id;
  }

  const isBan = action && action.type === "ban";
  // bans: everything except what the session blocks (the client's bannable list can be outdated)
  const available = isBan
    ? new Set(
        [...app.champsById.values()].filter((c) => !c.variant && !(cs.ban_blocked || []).includes(c.id)).map((c) => c.id)
      )
    : new Set(cs.pickable);
  // once locked (draft) there is nothing left to pick: the champion list goes away
  const canChoose = !bench && !me.locked && (!!action || me.can_set_intent);
  const offers = startChoice ? cs.offers || [] : [];
  updateGrid(available, canChoose, isBan, takenChampions(cs));
  $("picker").classList.toggle("hidden", !canChoose || offers.length > 0);
  renderOffers(offers, canChoose);
  renderBench(cs);

  const hint = $("grid-hint");
  hint.classList.toggle("hidden", canChoose || bench);
  hint.textContent = me.locked
    ? "✓ Gelockt – warte auf die anderen."
    : cs.phase === "FINALIZATION"
      ? "Zauber kannst du unten noch ändern."
      : "Warte, bis du dran bist …";

  // dock
  const lockBtn = $("btn-lock");
  lockBtn.textContent = bench ? "Zufall" : isBan ? "Bannen" : me.locked ? "Gelockt" : action ? "Lock-in" : "Warten …";
  lockBtn.classList.toggle("ban", !!isBan);
  lockBtn.disabled = !action || !app.selected;
  const shownChamp = app.selected || me.champion_id;
  const dockIcon = $("dock-icon");
  if (shownChamp) {
    const src = champIcon(shownChamp);
    if (dockIcon.getAttribute("src") !== src) dockIcon.setAttribute("src", src);
  } else dockIcon.removeAttribute("src");
  const champ = app.champsById.get(shownChamp);
  $("dock-name").textContent = champ ? champ.name : canChoose ? "Wählen" : "–";

  renderSpell($("spell1"), me.spell1_id);
  renderSpell($("spell2"), me.spell2_id);
  renderSkins(cs);
  renderChat();
}

// --- after the game ------------------------------------------------------------------

const fmtNumber = (n) => (n >= 1000 ? (n / 1000).toFixed(1).replace(".", ",") + "k" : String(n));

function renderEndOfGame(eog) {
  const banner = $("eog-banner");
  const title = eog.remake ? "Remake" : eog.win === true ? "Sieg" : eog.win === false ? "Niederlage" : "Spiel vorbei";
  banner.textContent = title;
  banner.className = "eog-banner " + (eog.remake ? "" : eog.win === true ? "win" : eog.win === false ? "loss" : "");
  $("eog-sub").textContent = [eog.mode === "CLASSIC" ? "" : eog.mode, eog.duration ? fmtTime(eog.duration) : ""].filter(Boolean).join(" · ");
  const me = eog.me;
  setHtml(
    $("eog-me"),
    me
      ? `<img src="${champIcon(me.champion_id)}" alt="">
        <div class="eog-me-text"><div class="eog-kda">${me.kills} / ${me.deaths} / ${me.assists}</div>
        <div class="muted small">${escapeHtml((app.champsById.get(me.champion_id) || {}).name || "")}</div></div>
        <div class="eog-stats"><span><b>${me.cs}</b> CS</span><span><b>${fmtNumber(me.damage)}</b> Schaden</span><span><b>${fmtNumber(me.gold)}</b> Gold</span></div>`
      : ""
  );
  setHtml(
    $("eog-teams"),
    eog.teams
      .map(
        (t) => `<div class="section-title ${t.win ? "win" : "loss"}">${t.mine ? "Dein Team" : "Gegner"} · ${t.win ? "Sieg" : "Niederlage"}</div>` +
          t.players
            .map(
              (p) => `<div class="eog-player${p.me ? " me" : ""}"><img src="${champIcon(p.champion_id)}" alt="">
              <span class="eog-name">${escapeHtml(p.me ? "Du" : p.name || "Spieler")}</span>
              <span class="eog-player-kda">${p.kills}/${p.deaths}/${p.assists}</span></div>`
            )
            .join("")
      )
      .join("")
  );
  const chat = app.state.features.chat || {};
  renderChatList($("eog-chat-messages"), "post_game", false);
  $("eog-chat-send").disabled = chat.room !== "post_game";
}

// --- chat (champ select) ------------------------------------------------------------

// Messages of a chat room into a list element; returns the messages shown
function renderChatList(list, room, forceBottom) {
  const chat = (app.state && app.state.features.chat) || { messages: [] };
  const messages = chat.room === room ? chat.messages : [];
  const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
  setHtml(
    list,
    messages.length
      ? messages
          .map((m) =>
            m.system
              ? `<div class="chat-system">${escapeHtml(m.body)}</div>`
              : `<div class="chat-msg${m.me ? " me" : ""}"><span class="chat-from">${escapeHtml(m.from)}</span><span class="chat-body">${escapeHtml(m.body)}</span></div>`
          )
          .join("")
      : `<p class="muted small chat-empty">${chat.room === room ? "Noch keine Nachrichten." : "Der Chat ist noch nicht bereit …"}</p>`
  );
  if (atBottom || forceBottom) list.scrollTop = list.scrollHeight;
  return messages;
}

async function sendChat(input, button) {
  const text = input.value.trim();
  if (!text) return;
  button.disabled = true;
  const result = await send("chat", "send", { text });
  button.disabled = false;
  if (result.ok) input.value = "";
}

function renderChat() {
  const chat = (app.state && app.state.features.chat) || { messages: [] };
  const messages = renderChatList($("chat-messages"), "champ_select", app.tab === "chat");
  $("chat-send").disabled = chat.room !== "champ_select";
  // unread: messages from others since the chat tab was last open
  const others = messages.filter((m) => !m.me && !m.system).map((m) => m.id);
  if (app.tab === "chat") app.chatSeen = new Set(others);
  const unread = others.filter((id) => !app.chatSeen.has(id)).length;
  $("chat-badge").textContent = unread;
  $("chat-badge").classList.toggle("hidden", unread === 0);
}

// --- ARAM: Mayhem offers -----------------------------------------------------------

function renderOffers(offers, canChoose) {
  $("offers").classList.toggle("hidden", !offers.length);
  setHtml(
    $("offers-list"),
    offers
      .map((id) => {
        const c = app.champsById.get(id);
        return `<button type="button" class="offer${id === app.selected ? " selected" : ""}" data-offer="${id}"${canChoose ? "" : " disabled"}>
          <img src="${champIcon(id)}" alt=""><span>${escapeHtml(c ? c.name : "")}</span></button>`;
      })
      .join("")
  );
}

// --- ARAM bench -----------------------------------------------------------------

function renderBench(cs) {
  const bench = cs.bench || {};
  $("aram").classList.toggle("hidden", !bench.enabled);
  if (!bench.enabled) return;
  const mine = cs.me.champion_id;
  const champ = app.champsById.get(mine);
  const icon = $("aram-icon");
  if (mine) {
    const src = champIcon(mine);
    if (icon.getAttribute("src") !== src) icon.setAttribute("src", src);
  } else icon.removeAttribute("src");
  $("aram-name").textContent = champ ? champ.name : "–";
  const reroll = $("btn-reroll");
  reroll.classList.toggle("hidden", !bench.can_reroll);
  reroll.disabled = bench.rerolls === 0;
  reroll.textContent = bench.rerolls == null ? "🎲 Neu würfeln" : `🎲 Neu würfeln (${bench.rerolls})`;
  setHtml(
    $("aram-bench"),
    bench.champions.length
      ? bench.champions
          .map((id) => {
            const c = app.champsById.get(id);
            return `<button type="button" class="champ-btn" data-bench="${id}"><img src="${champIcon(id)}" alt="">
              <span>${escapeHtml(c ? c.name : "")}</span></button>`;
          })
          .join("")
      : '<p class="muted small">Die Bank ist leer.</p>'
  );
}

// --- skins ------------------------------------------------------------------

// Skins sit below my champion on the pick tab: after lock-in, in bench modes (ARAM) always,
// because the champion can still change there until the end
function renderSkins(cs) {
  const bench = cs.bench && cs.bench.enabled;
  const mine = cs.me.champion_id;
  const show = !!mine && (bench || cs.me.locked);
  $("skins").classList.toggle("hidden", !show);
  if (!show) return;
  // the bench block already shows my champion
  $("my-champ").classList.toggle("hidden", bench);
  const icon = $("my-champ-icon");
  const src = champIcon(mine);
  if (icon.getAttribute("src") !== src) icon.setAttribute("src", src);
  const champ = app.champsById.get(mine);
  $("my-champ-name").textContent = champ ? champ.name : "–";

  const skins = cs.skins || [];
  const current = cs.me.skin_id;
  $("skins-hint").classList.toggle("hidden", skins.length > 0);
  $("skins-hint").textContent = "Lade Skins …";
  setHtml(
    $("skins-grid"),
    skins
      .map((sk) => {
        const sel = sk.id === current || sk.chromas.some((c) => c.id === current);
        const img = sk.tile ? `<img loading="lazy" src="${asset(sk.tile)}" alt="">` : `<div class="skin-noimg"></div>`;
        return `<button type="button" class="skin${sel ? " selected" : ""}" data-skin="${sk.id}">${img}
          <span>${escapeHtml(sk.name)}</span>${sk.chromas.length ? '<i class="skin-chroma-dot"></i>' : ""}</button>`;
      })
      .join("")
  );
  const parent = skins.find((sk) => sk.id === current || sk.chromas.some((c) => c.id === current));
  const chromas = parent ? parent.chromas : [];
  $("chromas").classList.toggle("hidden", !chromas.length);
  setHtml(
    $("chromas-list"),
    chromas.length
      ? [{ id: parent.id, name: "Standard", color: "", icon: "" }, ...chromas]
          .map(
            (c) => `<button type="button" class="chroma${c.id === current ? " selected" : ""}" data-skin="${c.id}"
              style="${c.color ? `background:${escapeHtml(c.color)}` : ""}" title="${escapeHtml(c.name)}">
              ${c.icon ? `<img src="${asset(c.icon)}" alt="">` : ""}</button>`
          )
          .join("")
      : ""
  );
}

async function chooseSkin(id) {
  const result = await send("champ_select", "skin", { skin_id: id });
  if (result.ok) navigator.vibrate && navigator.vibrate(20);
}

function renderSpell(btn, spellId) {
  const spell = app.spellsById.get(spellId);
  const url = spell ? `url("${asset(spell.icon)}")` : "";
  if (btn.dataset.url !== url) {
    btn.style.backgroundImage = url;
    btn.dataset.url = url;
  }
}

// --- champion grid --------------------------------------------------------

function buildGrid() {
  const grid = $("grid");
  grid.innerHTML = "";
  app.gridButtons.clear();
  const favIds = app.gameData.favorites || [];
  const favSet = new Set(favIds);

  const makeButton = (champ, fav) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "champ-btn" + (fav ? " fav" : "");
    btn.dataset.id = champ.id;
    btn.dataset.variant = champ.variant ? "1" : "0";
    btn.dataset.offered = champ.variant ? "0" : "1";
    btn.dataset.search = (champ.name + " " + champ.alias).toLowerCase();
    btn.dataset.roles = (champ.positions || []).join(" ");
    btn.innerHTML = `<img loading="lazy" src="${champIcon(champ.id)}" alt=""><span>${escapeHtml(champ.name)}</span>`;
    btn.addEventListener("click", () => onChampionTap(champ.id));
    return btn;
  };

  if (favIds.length) {
    const sep = document.createElement("div");
    sep.className = "grid-sep";
    sep.textContent = "★ Favoriten";
    grid.appendChild(sep);
    for (const id of favIds) {
      const champ = app.champsById.get(id);
      if (!champ) continue;
      const btn = makeButton(champ, true);
      grid.appendChild(btn);
      app.gridButtons.set("fav-" + id, btn);
    }
    const sep2 = document.createElement("div");
    sep2.className = "grid-sep";
    sep2.id = "grid-sep-rest";
    sep2.textContent = "Alle Champions";
    grid.appendChild(sep2);
  }
  for (const champ of app.gameData.champions) {
    if (favSet.has(champ.id)) continue;
    const btn = makeButton(champ, false);
    grid.appendChild(btn);
    app.gridButtons.set(champ.id, btn);
  }
  applySearch();
}

// Champions already banned or locked by anyone: shown greyed out with a label
function takenChampions(cs) {
  const taken = new Map();
  for (const id of [...cs.bans.ally, ...cs.bans.enemy]) taken.set(id, "Gebannt");
  for (const p of [...cs.my_team, ...cs.their_team]) {
    if (p.locked && p.champion_id && !p.is_me) taken.set(p.champion_id, "Gewählt");
  }
  return taken;
}

function updateGrid(available, canChoose, isBan, taken = new Map()) {
  const grid = $("grid");
  grid.classList.toggle("ban-mode", !!isBan);
  // an empty list means "unknown" (not loaded yet) - don't grey out everything
  const known = available.size > 0;
  for (const btn of app.gridButtons.values()) {
    const id = Number(btn.dataset.id);
    const label = taken.get(id) || "";
    const ok = canChoose && !label && (!known || available.has(id));
    // mode variants (e.g. Jade_Ahri) only show up when the current mode offers them
    btn.dataset.offered = btn.dataset.variant === "1" && !available.has(id) ? "0" : "1";
    btn.classList.toggle("unavailable", !ok);
    btn.classList.toggle("taken", !!label);
    btn.dataset.available = ok ? "1" : "0";
    btn.dataset.taken = label;
    btn.classList.toggle("selected", id === app.selected);
  }
  applySearch();
}

function setRole(role) {
  app.role = role;
  for (const btn of document.querySelectorAll("#role-filter .role")) {
    btn.classList.toggle("active", btn.dataset.role === role);
    btn.setAttribute("aria-pressed", btn.dataset.role === role);
  }
  applySearch();
}

function applySearch() {
  const q = $("search").value.trim().toLowerCase();
  // without role data from the client the filter would hide everything
  const hasRoles = app.gameData && app.gameData.champions.some((c) => (c.positions || []).length);
  $("role-filter").classList.toggle("hidden", !hasRoles);
  const role = hasRoles ? app.role : "";
  for (const btn of app.gridButtons.values()) {
    // a typed name is searched in all roles
    const matches = q ? btn.dataset.search.includes(q) : !role || btn.dataset.roles.split(" ").includes(role);
    // "verfügbar" hides champions I can't play at all; banned/picked ones stay visible, greyed out
    const availOk = !app.onlyAvailable || btn.dataset.available !== "0" || !!btn.dataset.taken;
    btn.classList.toggle("hidden", !(matches && availOk && btn.dataset.offered === "1"));
  }
  const rest = $("grid-sep-rest");
  if (rest) rest.textContent = role ? "Weitere Champions" : "Alle Champions";
  // headings only above champions that are shown
  for (const sep of document.querySelectorAll("#grid .grid-sep")) {
    let next = sep.nextElementSibling;
    while (next && !next.classList.contains("grid-sep") && next.classList.contains("hidden")) next = next.nextElementSibling;
    sep.classList.toggle("hidden", !!q || !next || next.classList.contains("grid-sep"));
  }
}

async function onChampionTap(id) {
  app.selected = id;
  app.selectedPending = true;
  render();
  const result = await send("champ_select", "hover", { champion_id: id });
  app.selectedPending = false;
  if (!result.ok) render();
}

// --- spells sheet -----------------------------------------------------------

function openSheet(slot) {
  const cs = app.state && app.state.features.champ_select;
  if (!cs || !cs.active) return;
  app.sheetSlot = slot;
  const current = slot === 1 ? cs.me.spell1_id : cs.me.spell2_id;
  $("sheet-slot").textContent = slot === 1 ? "(D)" : "(F)";
  const ids = cs.spells && cs.spells.length ? cs.spells : [...app.spellsById.keys()];
  $("sheet-spells").innerHTML = ids
    .map((id) => app.spellsById.get(id))
    .filter(Boolean)
    .map(
      (sp) => `<button type="button" class="sheet-spell${sp.id === current ? " current" : ""}" data-id="${sp.id}">
        <img src="${asset(sp.icon)}" alt=""><span>${escapeHtml(sp.name)}</span></button>`
    )
    .join("");
  $("sheet").classList.remove("hidden");
}

async function chooseSpell(id) {
  const cs = app.state.features.champ_select;
  let s1 = cs.me.spell1_id;
  let s2 = cs.me.spell2_id;
  if (app.sheetSlot === 1) {
    if (id === s2) s2 = s1; // swap like the client does
    s1 = id;
  } else {
    if (id === s1) s1 = s2;
    s2 = id;
  }
  $("sheet").classList.add("hidden");
  await send("champ_select", "spells", { spell1_id: s1, spell2_id: s2 });
}

// --- timers -------------------------------------------------------------------

function tick() {
  const s = app.state;
  if (!s || !app.online) return;
  const elapsed = (performance.now() - app.stateAt) / 1000;
  const f = s.features;

  const search = f.gameflow && f.gameflow.search;
  $("queue-timer").textContent = search ? fmtTime(search.time_in_queue + elapsed) : "";

  const rc = f.ready_check;
  if (rc && rc.active) {
    const left = Math.max(0, rc.remaining - elapsed);
    $("ready-seconds").textContent = Math.ceil(left);
    const ring = $("ring-fg");
    ring.style.strokeDashoffset = String(326.73 * (1 - left / rc.duration));
    ring.classList.toggle("urgent", left < 4);
  }

  const cs = f.champ_select;
  if (cs && cs.active) {
    const left = Math.max(0, cs.time_left_ms / 1000 - elapsed);
    const timeEl = $("cs-time");
    timeEl.textContent = Math.ceil(left);
    timeEl.classList.toggle("urgent", left < 8 && cs.turn.mine);
    const pct = cs.total_time_ms ? Math.min(100, (left * 1000 * 100) / cs.total_time_ms) : 0;
    $("cs-timebar").style.width = pct + "%";
    renderTurnAlert(cs, left);
  }
}

const TURN_ALERT_URGENT_S = 10;

// My pick/ban is open but another tab is shown: a bar under the tabs leads back,
// red and with a vibration once the time is nearly up
function renderTurnAlert(cs, left) {
  const action = cs.me.action;
  const show = !!action && !cs.me.locked && app.tab !== "pick";
  const alert = $("turn-alert");
  alert.classList.toggle("hidden", !show);
  if (!show) return;
  const urgent = left < TURN_ALERT_URGENT_S;
  const verb = action.type === "ban" ? "bannen" : "wählen";
  alert.textContent = urgent ? `⏰ Noch ${Math.ceil(left)} s – jetzt ${verb}! Zur Auswahl →` : `Du bist dran: ${verb} – zur Auswahl →`;
  alert.classList.toggle("urgent", urgent);
  if (urgent && app.turnAlertVibrated !== action.id) {
    app.turnAlertVibrated = action.id;
    navigator.vibrate && navigator.vibrate([200, 100, 200]);
  }
}

// --- wiring -----------------------------------------------------------------

$("btn-accept").addEventListener("click", () => send("ready_check", "accept"));
for (const btn of document.querySelectorAll(".tab")) btn.addEventListener("click", () => setTab(btn.dataset.tab));
$("turn-alert").addEventListener("click", () => setTab("pick"));
$("strip-ally").addEventListener("click", (ev) => {
  const slot = ev.target.closest("[data-cell]");
  if (slot) openSwapSheet(Number(slot.dataset.cell));
});
$("list-sheet-body").addEventListener("click", async (ev) => {
  const btn = ev.target.closest(".swap-item");
  if (!btn || btn.disabled) return;
  const d = btn.dataset;
  lobbyUI.closeSheet();
  const result = d.swapRequest
    ? await send("champ_select", "swap_request", { kind: d.swapRequest, cell_id: Number(d.cell) })
    : await send("champ_select", "swap_" + d.swapAction, { kind: d.kind, swap_id: Number(d.swap) });
  if (result.ok && d.swapRequest) toast("Anfrage gesendet.", "info");
});
$("role-filter").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-role]");
  if (btn) setRole(btn.dataset.role);
});
$("overview-ally").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-swap-request]");
  if (!btn) return;
  btn.disabled = true;
  const result = await send("champ_select", "swap_request", { kind: btn.dataset.swapRequest, cell_id: Number(btn.dataset.cell) });
  if (result.ok) toast("Anfrage gesendet.", "info");
  else btn.disabled = false;
});
$("swap-bar").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-swap-action]");
  if (!btn) return;
  btn.disabled = true;
  await send("champ_select", "swap_" + btn.dataset.swapAction, { kind: btn.dataset.kind, swap_id: Number(btn.dataset.swap) });
});
$("btn-open-runes").addEventListener("click", () => {
  app.runesOpen = true;
  render();
});
$("btn-runes-back").addEventListener("click", () => {
  app.runesOpen = false;
  render();
});
$("btn-decline").addEventListener("click", () => send("ready_check", "decline"));
$("btn-search-start").addEventListener("click", async (ev) => {
  ev.currentTarget.disabled = true;
  await send("lobby", "start_search");
  render();
});
$("btn-dodge").addEventListener("click", async () => {
  const cs = app.state && app.state.features.champ_select;
  if (!cs || !cs.active) return;
  const question = cs.is_custom
    ? "Champion-Auswahl wirklich verlassen?"
    : "Champion-Auswahl wirklich verlassen (Dodge)?\n\nDas gibt eine Queue-Sperre und kostet in Ranked LP.";
  if (!window.confirm(question)) return;
  const btn = $("btn-dodge");
  btn.disabled = true; // leaving is checked against the client, takes a moment
  const result = await send("champ_select", "dodge", { confirm: true });
  btn.disabled = false;
  if (result.ok) toast("Champion-Auswahl verlassen.", "info");
});
for (const box of document.querySelectorAll(".auto-accept-toggle")) {
  box.addEventListener("change", async () => {
    box.dataset.busy = "1";
    const result = await send("ready_check", "set_auto_accept", { enabled: box.checked });
    delete box.dataset.busy;
    if (result.ok) toast(box.checked ? "Auto-Accept ist an." : "Auto-Accept ist aus.", "info");
    render();
  });
}
$("auto-update-toggle").addEventListener("change", async () => {
  const box = $("auto-update-toggle");
  box.dataset.busy = "1";
  const result = await send("update", "set_auto_install", { enabled: box.checked });
  delete box.dataset.busy;
  if (result.ok) toast(box.checked ? "Automatische Updates sind an." : "Automatische Updates sind aus.", "info");
  render();
});
$("btn-search-cancel").addEventListener("click", () => send("lobby", "cancel_search"));
$("btn-lobby-runes").addEventListener("click", () => {
  app.runesOpen = true;
  render();
});
$("btn-lock").addEventListener("click", async () => {
  const btn = $("btn-lock");
  btn.disabled = true;
  const result = await send("champ_select", "lock", app.selected ? { champion_id: app.selected } : {});
  if (!result.ok) render();
});
$("offers-list").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-offer]");
  if (btn && !btn.disabled) onChampionTap(Number(btn.dataset.offer));
});
$("aram-bench").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-bench]");
  if (!btn) return;
  btn.disabled = true;
  await send("champ_select", "bench_swap", { champion_id: Number(btn.dataset.bench) });
  btn.disabled = false;
});
$("btn-reroll").addEventListener("click", async (ev) => {
  ev.currentTarget.disabled = true;
  await send("champ_select", "reroll");
  render();
});
$("chat-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  sendChat($("chat-input"), $("chat-send"));
});
$("lobby-chat-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  sendChat($("lobby-chat-input"), $("lobby-chat-send"));
});
$("eog-chat-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  sendChat($("eog-chat-input"), $("eog-chat-send"));
});
$("btn-play-again").addEventListener("click", async (ev) => {
  ev.currentTarget.disabled = true;
  const result = await send("end_of_game", "play_again");
  ev.currentTarget.disabled = false;
  if (result.ok) toast("Zurück in die Lobby.", "info");
});
$("btn-eog-close").addEventListener("click", () => {
  const eog = app.state && app.state.features.end_of_game;
  if (eog && eog.game_id) app.eogClosed = eog.game_id;
  render();
});
$("skins").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-skin]");
  if (btn) chooseSkin(Number(btn.dataset.skin));
});
$("search").addEventListener("input", applySearch);
$("btn-only-available").addEventListener("click", (ev) => {
  app.onlyAvailable = !app.onlyAvailable;
  ev.currentTarget.classList.toggle("active", app.onlyAvailable);
  applySearch();
});
$("spell1").addEventListener("click", () => openSheet(1));
$("spell2").addEventListener("click", () => openSheet(2));
$("sheet-close").addEventListener("click", () => $("sheet").classList.add("hidden"));
$("sheet").addEventListener("click", (ev) => {
  if (ev.target.id === "sheet") $("sheet").classList.add("hidden");
});
$("sheet-spells").addEventListener("click", (ev) => {
  const btn = ev.target.closest(".sheet-spell");
  if (btn) chooseSpell(Number(btn.dataset.id));
});

// reconnect immediately when the phone wakes up / app comes to front
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && !app.ws) connect();
});

setInterval(tick, 200);
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
connect();
