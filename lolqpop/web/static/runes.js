"use strict";

// Rune pages: select, apply recommendations, edit. Uses helpers from app.js
// ($, app, send, toast, asset, escapeHtml).

window.runesUI = (() => {
  const panel = $("runes-panel");
  const ui = {
    recsKey: null, // "champion:position" the recommendations were loaded for
    recs: null,
    recsLoading: false,
    editor: null, // see newEditor()
  };

  // --- data helpers --------------------------------------------------------

  const runeData = () => (app.gameData && app.gameData.runes) || { styles: [], perks: {} };
  const styleById = (id) => runeData().styles.find((s) => s.id === id);
  const perkInfo = (id) => runeData().perks[String(id)];
  const runesState = () => (app.state && app.state.features && app.state.features.runes) || { pages: [] };
  const mainSlots = (style) => style.slots.filter((s) => s.type !== "kStatMod");
  const secondarySlots = (style) => style.slots.filter((s) => s.type !== "kStatMod" && s.type !== "kKeyStone");
  const shardSlots = (style) => style.slots.filter((s) => s.type === "kStatMod");

  function perkImg(id, cls = "") {
    const p = perkInfo(id);
    return p ? `<img class="${cls}" src="${asset(p.icon)}" alt="" title="${escapeHtml(p.name)}">` : "";
  }

  function styleImg(id, cls = "") {
    const s = styleById(id);
    return s ? `<img class="${cls}" src="${asset(s.icon)}" alt="" title="${escapeHtml(s.name)}">` : "";
  }

  // --- mounting ------------------------------------------------------------

  function mount(container) {
    if (panel.parentElement !== container) container.appendChild(panel);
    update();
  }

  function update() {
    if (!panel.offsetParent) return; // not visible
    renderPages();
    loadRecommendations();
    renderRecs();
    if (ui.editor) renderEditor();
    $("rune-editor").classList.toggle("hidden", !ui.editor);
    for (const el of panel.querySelectorAll(".runes-section, .runes-actions")) {
      el.classList.toggle("editing", !!ui.editor);
    }
    // the lock-in dock would sit right under "Speichern": hide it while editing
    document.body.classList.toggle("rune-editing", !!ui.editor);
  }

  // --- page list -------------------------------------------------------------

  function renderPages() {
    const pages = runesState().pages || [];
    const html = pages.length
      ? pages
          .map(
            (p) => `<div class="rune-page-row">
              <button type="button" class="rune-page${p.current ? " current" : ""}" data-page="${p.id}">
              <span class="rp-icons">${styleImg(p.primary)}${styleImg(p.sub, "small")}</span>
              <span class="rp-name">${escapeHtml(p.name)}</span>
              ${p.current ? '<span class="rp-check">✓</span>' : ""}</button>
              ${p.editable ? `<button type="button" class="rp-edit" data-edit-page="${p.id}" aria-label="Seite bearbeiten">✎</button>` : ""}
              </div>`
          )
          .join("")
      : '<p class="muted small">Keine Runenseiten gefunden.</p>';
    setHtml($("rune-pages"), html);
  }

  async function selectPage(pageId) {
    const page = (runesState().pages || []).find((p) => p.id === pageId);
    if (!page || page.current) return;
    await send("runes", "select_page", { page_id: pageId });
  }

  // --- recommendations ---------------------------------------------------------

  function myChampion() {
    const cs = app.state && app.state.features.champ_select;
    if (!cs || !cs.active || !cs.me.champion_id) return null;
    return { champion_id: cs.me.champion_id, position: cs.me.position };
  }

  async function loadRecommendations() {
    const mine = myChampion();
    const key = mine ? `${mine.champion_id}:${mine.position}` : null;
    if (key === ui.recsKey) return;
    ui.recsKey = key;
    ui.recs = null;
    if (!mine) return;
    ui.recsLoading = true;
    const result = await send("runes", "recommendations", mine);
    ui.recsLoading = false;
    if (ui.recsKey === key && result.ok) {
      ui.recs = result.data.pages;
      renderRecs();
    }
  }

  function renderRecs() {
    const mine = myChampion();
    $("rune-recs").classList.toggle("hidden", !mine);
    if (!mine) return;
    const champ = app.champsById.get(mine.champion_id);
    $("rune-recs-title").textContent = `Empfohlen für ${champ ? champ.name : "deinen Champion"}`;
    let html;
    if (ui.recsLoading || ui.recs === null) html = '<p class="muted small">Lade Empfehlungen …</p>';
    else if (!ui.recs.length) html = '<p class="muted small">Keine Empfehlung verfügbar.</p>';
    else
      html = ui.recs
        .map(
          (r, i) => `<div class="rune-rec">
            <div class="rr-icons">${perkImg(r.perks[0], "keystone")}${styleImg(r.primary)}${styleImg(r.sub, "small")}</div>
            <div class="rr-text"><b>${escapeHtml((perkInfo(r.perks[0]) || {}).name || "")}</b>
              <span class="muted small">${escapeHtml(r.label)}</span></div>
            <div class="rr-buttons">
              <button type="button" class="chip" data-rec-edit="${i}">Anpassen</button>
              <button type="button" class="chip active" data-rec-apply="${i}">Übernehmen</button>
            </div></div>`
        )
        .join("");
    setHtml($("rune-recs-list"), html);
  }

  // --- saving ------------------------------------------------------------------

  async function save(page, pageId) {
    const payload = { primary: page.primary, sub: page.sub, perks: page.perks };
    if (pageId != null) payload.page_id = pageId;
    let result = await send("runes", "save", payload);
    if (result.ok && result.data && result.data.confirm) {
      if (!window.confirm(result.data.confirm)) return false;
      result = await send("runes", "save", { ...payload, overwrite: true });
    }
    if (result.ok && result.data && result.data.saved) {
      toast(`Gespeichert in „${result.data.saved}“ und aktiviert.`, "info");
      return true;
    }
    return false;
  }

  // --- editor --------------------------------------------------------------------

  function newEditor(title, pageId, page) {
    const ed = { title, pageId, primary: null, keystone: null, rows: [null, null, null], sub: null, sec: [], shards: [null, null, null] };
    const styles = runeData().styles;
    if (page) {
      ed.primary = page.primary;
      ed.keystone = page.perks[0];
      ed.rows = page.perks.slice(1, 4);
      ed.sub = page.sub;
      const sub = styleById(page.sub);
      for (const perk of page.perks.slice(4, 6)) {
        const row = sub ? secondarySlots(sub).findIndex((sl) => sl.perks.includes(perk)) : -1;
        if (row >= 0) ed.sec.push({ row, perk });
      }
      ed.shards = page.perks.slice(6, 9);
    } else if (styles.length) {
      ed.primary = styles[0].id;
    }
    return ed;
  }

  function editorPayload(ed) {
    const sec = [...ed.sec].sort((a, b) => a.row - b.row).map((s) => s.perk);
    const perks = [ed.keystone, ...ed.rows, ...sec, ...ed.shards];
    const complete = ed.primary && ed.sub && sec.length === 2 && perks.every((p) => p);
    return complete ? { primary: ed.primary, sub: ed.sub, perks } : null;
  }

  function perkRow(kind, rowIndex, perks, selected, extraCls = "") {
    return `<div class="perk-row ${extraCls}">${perks
      .map(
        (id) => `<button type="button" class="perk${selected === id ? " sel" : ""}" data-kind="${kind}" data-row="${rowIndex}" data-id="${id}">
          ${perkImg(id)}</button>`
      )
      .join("")}</div>`;
  }

  function renderEditor() {
    const ed = ui.editor;
    const styles = runeData().styles;
    $("rune-editor-title").textContent = ed.title;

    setHtml(
      $("ed-primary"),
      styles
        .map((s) => `<button type="button" class="style-btn${s.id === ed.primary ? " sel" : ""}" data-kind="primary" data-id="${s.id}">${styleImg(s.id)}</button>`)
        .join("")
    );

    const primary = styleById(ed.primary);
    let primaryHtml = "";
    if (primary) {
      const slots = mainSlots(primary);
      primaryHtml += perkRow("keystone", 0, slots[0].perks, ed.keystone, "keystones");
      const ks = perkInfo(ed.keystone);
      primaryHtml += `<div class="perk-caption">${ks ? escapeHtml(ks.name) : "Schlüsselrune wählen"}</div>`;
      slots.slice(1).forEach((slot, i) => (primaryHtml += perkRow("row", i, slot.perks, ed.rows[i])));
    }
    setHtml($("ed-primary-slots"), primaryHtml);

    const allowed = primary ? primary.allowed_sub_styles : [];
    setHtml(
      $("ed-sub"),
      styles
        .filter((s) => s.id !== ed.primary && (!allowed.length || allowed.includes(s.id)))
        .map((s) => `<button type="button" class="style-btn${s.id === ed.sub ? " sel" : ""}" data-kind="sub" data-id="${s.id}">${styleImg(s.id)}</button>`)
        .join("")
    );

    const sub = styleById(ed.sub);
    let subHtml = "";
    if (sub) {
      secondarySlots(sub).forEach((slot, i) => {
        const pick = ed.sec.find((s) => s.row === i);
        subHtml += perkRow("sec", i, slot.perks, pick ? pick.perk : null);
      });
    } else {
      subHtml = '<p class="muted small">Nebenpfad wählen</p>';
    }
    setHtml($("ed-sub-slots"), subHtml);

    let shardHtml = "";
    if (primary) shardSlots(primary).forEach((slot, i) => (shardHtml += perkRow("shard", i, slot.perks, ed.shards[i], "shards")));
    setHtml($("ed-shards"), shardHtml);

    $("btn-rune-save").disabled = !editorPayload(ed);
  }

  function onEditorClick(ev) {
    const btn = ev.target.closest("[data-kind]");
    if (!btn || !ui.editor) return;
    const ed = ui.editor;
    const id = Number(btn.dataset.id);
    const row = Number(btn.dataset.row);
    switch (btn.dataset.kind) {
      case "primary": {
        if (id === ed.primary) return;
        ed.primary = id;
        ed.keystone = null;
        ed.rows = [null, null, null];
        const allowed = styleById(id).allowed_sub_styles;
        if (ed.sub === id || (allowed.length && !allowed.includes(ed.sub))) {
          ed.sub = null;
          ed.sec = [];
        }
        // shard rows are the same for all paths, keep valid ones
        shardSlots(styleById(id)).forEach((slot, i) => {
          if (!slot.perks.includes(ed.shards[i])) ed.shards[i] = null;
        });
        break;
      }
      case "keystone":
        ed.keystone = id;
        break;
      case "row":
        ed.rows[row] = id;
        break;
      case "sub":
        if (id !== ed.sub) {
          ed.sub = id;
          ed.sec = [];
        }
        break;
      case "sec": {
        const existing = ed.sec.find((s) => s.row === row);
        if (existing) existing.perk = id;
        else {
          ed.sec.push({ row, perk: id });
          if (ed.sec.length > 2) ed.sec.shift(); // only two rows allowed, drop the oldest
        }
        break;
      }
      case "shard":
        ed.shards[row] = id;
        break;
    }
    renderEditor();
  }

  function openEditor(editor) {
    if (!runeData().styles.length) {
      toast("Runendaten noch nicht geladen.");
      return;
    }
    ui.editor = editor;
    update();
    $("rune-editor").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function closeEditor() {
    ui.editor = null;
    document.body.classList.remove("rune-editing");
    update();
  }

  function editPage(pageId) {
    const page = (runesState().pages || []).find((p) => p.id === pageId);
    if (!page) return;
    if (!page.editable) return toast("Diese Seite kann nicht bearbeitet werden.");
    openEditor(newEditor(`„${page.name}“ bearbeiten`, page.id, page.perks.length === 9 ? page : null));
  }

  // --- wiring ----------------------------------------------------------------------

  $("rune-pages").addEventListener("click", (ev) => {
    const edit = ev.target.closest("[data-edit-page]");
    if (edit) return editPage(Number(edit.dataset.editPage));
    const btn = ev.target.closest("[data-page]");
    if (btn) selectPage(Number(btn.dataset.page));
  });

  $("rune-recs-list").addEventListener("click", async (ev) => {
    const apply = ev.target.closest("[data-rec-apply]");
    const edit = ev.target.closest("[data-rec-edit]");
    if (apply && ui.recs) {
      apply.disabled = true;
      await save(ui.recs[Number(apply.dataset.recApply)], null);
      apply.disabled = false;
    } else if (edit && ui.recs) {
      openEditor(newEditor("Empfehlung anpassen (Seite „LoLQPop“)", null, ui.recs[Number(edit.dataset.recEdit)]));
    }
  });


  $("btn-rune-new").addEventListener("click", () => openEditor(newEditor("Neue Seite (wird als „LoLQPop“ gespeichert)", null, null)));
  $("btn-rune-cancel").addEventListener("click", closeEditor);
  $("btn-rune-save").addEventListener("click", async () => {
    const payload = editorPayload(ui.editor);
    if (!payload) return;
    $("btn-rune-save").disabled = true;
    const ok = await save(payload, ui.editor.pageId);
    if (ok) closeEditor();
    else renderEditor();
  });
  $("rune-editor").addEventListener("click", onEditorClick);

  // start inside the champ select tab
  $("tab-runes").appendChild(panel);

  return { mount, update, closeEditor };
})();
