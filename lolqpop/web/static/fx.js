"use strict";

// Short moments of motion: start, champ select opening, lock-in. The ready check animates in CSS only.
// Every overlay lets taps through (pointer-events: none), and nothing plays with "reduce motion".

window.fx = (() => {
  const el = (id) => document.getElementById(id);
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  const timers = {};

  function play(id, ms) {
    if (still.matches || document.hidden) return;
    const node = el(id);
    clearTimeout(timers[id]);
    node.classList.add("hidden");
    void node.offsetWidth; // restart the CSS animations
    node.classList.remove("hidden");
    timers[id] = setTimeout(() => node.classList.add("hidden"), ms);
  }

  function stop(id) {
    clearTimeout(timers[id]);
    el(id).classList.add("hidden");
  }

  // Once per app start, not on every reload
  function splash() {
    let seen = false;
    try {
      seen = !!sessionStorage.getItem("splash");
      sessionStorage.setItem("splash", "1");
    } catch (e) {
      /* private mode: just play it */
    }
    if (!seen) play("splash", 1500);
  }

  function lockIn(icon, name) {
    el("lock-flash-icon").src = icon;
    el("lock-flash-name").textContent = name;
    play("lock-flash", 1250);
  }

  splash();
  return { champSelect: () => play("cs-intro", 1150), lockIn, endSplash: () => stop("splash") };
})();
