"use strict";

// Favorite champions from the phone: tap to add/remove, saved in config.toml on the PC.
// Uses helpers from app.js ($, app, send, toast, champIcon, escapeHtml, setHtml, buildGrid, render).

window.favoritesUI = (() => {
  let built = false;
  let saving = false;
  const buttons = new Map(); // champion id -> grid button

  const favorites = () => (app.gameData && app.gameData.favorites) || [];

  function buildFavGrid() {
    const grid = $("fav-grid");
    grid.innerHTML = "";
    buttons.clear();
    for (const champ of app.gameData.champions) {
      if (champ.variant) continue;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "champ-btn";
      btn.dataset.id = champ.id;
      btn.dataset.search = (champ.name + " " + champ.alias).toLowerCase();
      btn.innerHTML = `<img loading="lazy" src="${champIcon(champ.id)}" alt=""><span>${escapeHtml(champ.name)}</span>`;
      grid.appendChild(btn);
      buttons.set(champ.id, btn);
    }
    built = true;
    applySearch();
  }

  function applySearch() {
    const q = $("fav-search").value.trim().toLowerCase();
    for (const btn of buttons.values()) btn.classList.toggle("hidden", !!q && !btn.dataset.search.includes(q));
  }

  function renderFavs() {
    if (!app.gameData) {
      setHtml($("fav-list"), '<p class="muted small">Lade Champions …</p>');
      return;
    }
    if (!built) buildFavGrid();
    const favs = favorites();
    const favSet = new Set(favs);
    for (const [id, btn] of buttons) btn.classList.toggle("fav-on", favSet.has(id));
    setHtml(
      $("fav-list"),
      favs.length
        ? favs
            .map((id) => {
              const c = app.champsById.get(id);
              return `<button type="button" class="fav-chip" data-fav="${id}" title="Entfernen"><img src="${champIcon(id)}" alt="">
                <span>${escapeHtml(c ? c.name : "")}</span><i>✕</i></button>`;
            })
            .join("")
        : '<p class="muted small">Noch keine Favoriten.</p>'
    );
  }

  async function toggle(id) {
    if (saving) return;
    const favs = favorites();
    const next = favs.includes(id) ? favs.filter((f) => f !== id) : [...favs, id];
    saving = true;
    const result = await send("champ_select", "set_favorites", { champion_ids: next });
    saving = false;
    if (!result.ok) return;
    app.gameData.favorites = result.data || next;
    buildGrid(); // champ select grid: favorites first
    render();
  }

  $("fav-grid").addEventListener("click", (ev) => {
    const btn = ev.target.closest(".champ-btn");
    if (btn) toggle(Number(btn.dataset.id));
  });
  $("fav-list").addEventListener("click", (ev) => {
    const chip = ev.target.closest("[data-fav]");
    if (chip) toggle(Number(chip.dataset.fav));
  });
  $("fav-search").addEventListener("input", applySearch);
  for (const btn of document.querySelectorAll(".open-favs")) {
    btn.addEventListener("click", () => {
      app.favsOpen = true;
      app.runesOpen = app.reportOpen = false;
      window.scrollTo(0, 0);
      render();
    });
  }
  $("btn-favs-back").addEventListener("click", () => {
    app.favsOpen = false;
    render();
  });

  // new game data (other client version): rebuild the grid next time
  function reset() {
    built = false;
  }

  return { renderFavs, reset };
})();
