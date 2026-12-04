"use strict";

// Lobby from the phone: create a lobby / change the mode, positions, invite friends,
// answer received invitations. Uses helpers from app.js ($, app, send, toast, asset, escapeHtml, setHtml).

window.lobbyUI = (() => {
  const POSITION_NAMES = {
    TOP: "Top",
    JUNGLE: "Jungle",
    MIDDLE: "Mid",
    BOTTOM: "ADC",
    UTILITY: "Support",
    FILL: "Fill",
    UNSELECTED: "–",
  };
  const STATUS_NAMES = { chat: "Online", away: "Abwesend", dnd: "Beschäftigt", ingame: "Im Spiel", mobile: "Mobil", offline: "Offline" };
  let lobbyState = {};
  let sheetMode = null; // "queues" | "custom" | "positions" | "friends"
  let positionSlot = 0;

  // --- received invitations (start screen and lobby) ---------------------------

  function renderReceived() {
    const received = lobbyState.received || [];
    const html = received
      .map(
        (inv) => `<div class="invite-card">
          <div class="invite-text">✉ <b>${escapeHtml(inv.from)}</b> lädt dich ein${inv.queue ? ` <span class="muted">(${escapeHtml(inv.queue)})</span>` : ""}</div>
          <div class="invite-buttons">
            <button type="button" class="chip" data-decline="${escapeHtml(inv.id)}">Ablehnen</button>
            <button type="button" class="chip active" data-accept="${escapeHtml(inv.id)}"${inv.can_accept ? "" : " disabled"}>Annehmen</button>
          </div></div>`
      )
      .join("");
    for (const el of document.querySelectorAll(".received-invites")) setHtml(el, html);
  }

  // --- lobby tools ----------------------------------------------------------------

  function renderLobbyTools(lobby, searching) {
    $("btn-lobby-mode").classList.toggle("hidden", !lobby.is_leader || searching);
    $("btn-invite").classList.toggle("hidden", !lobby.can_invite);
    const showPositions = lobby.show_positions && !searching;
    $("lobby-positions").classList.toggle("hidden", !showPositions);
    if (showPositions) {
      const mine = lobby.my_positions || ["UNSELECTED", "UNSELECTED"];
      for (const btn of document.querySelectorAll(".pos-btn")) {
        const slot = Number(btn.dataset.slot);
        btn.textContent = `${slot + 1}. ${POSITION_NAMES[mine[slot]] || mine[slot]}`;
        btn.classList.toggle("hidden", slot === 1 && mine[0] === "FILL");
      }
    }
  }

  // --- sheet ------------------------------------------------------------------------

  function openSheet(mode, title, html) {
    sheetMode = mode;
    $("list-sheet-title").textContent = title;
    $("list-sheet-body").innerHTML = html;
    $("list-sheet").classList.remove("hidden");
  }

  function closeSheet() {
    sheetMode = null;
    $("list-sheet").classList.add("hidden");
  }

  function openQueues() {
    const queues = lobbyState.queues || [];
    if (!queues.length) return toast("Keine Spielmodi gefunden. Läuft der Client?");
    let html = "";
    let group = null;
    for (const q of queues) {
      if (q.group !== group) {
        group = q.group;
        html += `<div class="section-title">${escapeHtml(group)}</div>`;
      }
      const current = lobbyState.active && lobbyState.queue_id === q.id;
      html += `<button type="button" class="list-item${current ? " current" : ""}" data-queue="${q.id}">
        <span>${escapeHtml(q.name)}</span>${q.ranked ? '<span class="tag">Ranked</span>' : ""}${current ? "<span>✓</span>" : ""}</button>`;
    }
    const custom = lobbyState.custom_modes || [];
    if (custom.length) {
      html += '<div class="section-title">Benutzerdefiniert</div>';
      for (const m of custom) {
        html += `<button type="button" class="list-item" data-custom="${escapeHtml(m.key)}"><span>${escapeHtml(m.name)}</span><span>›</span></button>`;
      }
    }
    openSheet("queues", lobbyState.active ? "Modus ändern" : "Lobby erstellen", html);
  }

  // Custom game: name and optional password, then create
  function openCustomForm(key) {
    const mode = (lobbyState.custom_modes || []).find((m) => m.key === key);
    if (!mode) return;
    const html = `<form id="custom-form" class="custom-form" autocomplete="off" data-mode="${escapeHtml(key)}">
        <div class="muted small">Modus</div><div class="custom-mode">${escapeHtml(mode.name)}</div>
        <label class="muted small" for="custom-name">Name des Spiels</label>
        <input id="custom-name" type="text" maxlength="30" value="LoLQPop" required>
        <label class="muted small" for="custom-password">Passwort (optional)</label>
        <input id="custom-password" type="text" maxlength="20" autocapitalize="off" spellcheck="false">
        <button class="btn btn-accept" type="submit">Spiel erstellen</button>
      </form>`;
    openSheet("custom", "Benutzerdefiniertes Spiel", html);
  }

  function openPositions(slot) {
    positionSlot = slot;
    const mine = lobbyState.my_positions || ["UNSELECTED", "UNSELECTED"];
    const options = slot === 0 ? ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY", "FILL"] : ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"];
    const html = options
      .filter((p) => slot === 0 || p !== mine[0])
      .map((p) => `<button type="button" class="list-item${mine[slot] === p ? " current" : ""}" data-position="${p}">
        <span>${POSITION_NAMES[p]}</span>${mine[slot] === p ? "<span>✓</span>" : ""}</button>`)
      .join("");
    openSheet("positions", slot === 0 ? "Erste Position" : "Zweite Position", `<div class="pos-grid">${html}</div>`);
  }

  async function openFriends() {
    openSheet("friends", "Freunde einladen", '<p class="muted small">Lade Freundesliste …</p>');
    const result = await send("lobby", "friends");
    if (sheetMode !== "friends") return;
    if (!result.ok) {
      $("list-sheet-body").innerHTML = '<p class="muted small">Freundesliste konnte nicht geladen werden.</p>';
      return;
    }
    const friends = result.data || [];
    const inLobby = new Set((lobbyState.members || []).map((m) => m.name));
    const invited = new Set((lobbyState.invitations || []).map((i) => i.name));
    $("list-sheet-body").innerHTML = friends.length
      ? friends
          .map((f) => {
            const icon = f.icon ? `<img src="${asset(f.icon)}" alt="">` : '<div class="lm-noicon"></div>';
            let action = `<button type="button" class="chip active" data-invite="${escapeHtml(f.puuid)}">Einladen</button>`;
            if (inLobby.has(f.name)) action = '<span class="muted small">In der Lobby</span>';
            else if (invited.has(f.name)) action = '<span class="muted small">Eingeladen</span>';
            else if (!f.online) action = "";
            return `<div class="friend${f.online ? "" : " offline"}">${icon}
              <div class="friend-text"><b>${escapeHtml(f.name)}</b><span class="muted small">${STATUS_NAMES[f.status] || f.status}</span></div>
              ${action}</div>`;
          })
          .join("")
      : '<p class="muted small">Keine Freunde gefunden.</p>';
  }

  // --- wiring -------------------------------------------------------------------------

  $("btn-create-lobby").addEventListener("click", openQueues);
  $("btn-lobby-mode").addEventListener("click", openQueues);
  $("btn-invite").addEventListener("click", openFriends);
  $("lobby-members").addEventListener("click", (ev) => {
    if (ev.target.closest("[data-invite-slot]")) openFriends();
  });
  $("btn-leave-lobby").addEventListener("click", async () => {
    const result = await send("lobby", "leave_lobby");
    if (result.ok) toast("Lobby verlassen.", "info");
  });
  for (const btn of document.querySelectorAll(".pos-btn")) btn.addEventListener("click", () => openPositions(Number(btn.dataset.slot)));
  $("list-sheet-close").addEventListener("click", closeSheet);
  $("list-sheet").addEventListener("click", (ev) => {
    if (ev.target.id === "list-sheet") closeSheet();
  });

  $("list-sheet-body").addEventListener("click", async (ev) => {
    const queue = ev.target.closest("[data-queue]");
    const position = ev.target.closest("[data-position]");
    const invite = ev.target.closest("[data-invite]");
    const custom = ev.target.closest("[data-custom]");
    if (custom) {
      openCustomForm(custom.dataset.custom);
    } else if (queue) {
      closeSheet();
      const result = await send("lobby", "create_lobby", { queue_id: Number(queue.dataset.queue) });
      if (result.ok) app.runesOpen = false;
    } else if (position) {
      const mine = [...(lobbyState.my_positions || ["UNSELECTED", "UNSELECTED"])];
      mine[positionSlot] = position.dataset.position;
      if (positionSlot === 0 && mine[1] === mine[0]) mine[1] = "UNSELECTED";
      closeSheet();
      await send("lobby", "set_positions", { first: mine[0], second: mine[1] });
    } else if (invite) {
      invite.disabled = true;
      const result = await send("lobby", "invite", { puuid: invite.dataset.invite });
      if (result.ok) invite.outerHTML = '<span class="muted small">Eingeladen</span>';
      else invite.disabled = false;
    }
  });

  $("list-sheet-body").addEventListener("submit", async (ev) => {
    if (ev.target.id !== "custom-form") return;
    ev.preventDefault();
    const form = ev.target;
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    const result = await send("lobby", "create_custom", {
      mode: form.dataset.mode,
      name: $("custom-name").value,
      password: $("custom-password").value,
    });
    button.disabled = false;
    if (result.ok) {
      closeSheet();
      app.runesOpen = false;
    }
  });

  document.addEventListener("click", async (ev) => {
    const accept = ev.target.closest(".received-invites [data-accept]");
    const decline = ev.target.closest(".received-invites [data-decline]");
    if (accept) {
      accept.disabled = true;
      await send("lobby", "accept_invite", { id: accept.dataset.accept });
    } else if (decline) {
      decline.disabled = true;
      await send("lobby", "decline_invite", { id: decline.dataset.decline });
    }
  });

  function update(lobby, flow) {
    lobbyState = lobby;
    renderReceived();
    // creating a lobby only makes sense when there is none and no game is running
    const canCreate = !lobby.active && ["None", "Lobby", "EndOfGame", "WaitingForStats", "PreEndOfGame"].includes(flow.phase);
    $("btn-create-lobby").classList.toggle("hidden", !canCreate);
    if (sheetMode === "positions" && !lobby.active) closeSheet();
  }

  return { update, renderLobbyTools };
})();
