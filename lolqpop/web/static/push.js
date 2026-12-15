"use strict";

// Browser push setup: certificate (on http), home screen app (iOS), subscribe on this phone.
// Uses helpers from app.js ($, app, send, toast, render).

window.pushUI = (() => {
  const secure = window.isSecureContext && location.protocol === "https:";
  const standalone = window.navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
  const supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  let subscribed = null; // null = unknown, then true/false for this phone
  let busy = false;

  function b64ToBytes(text) {
    const pad = "=".repeat((4 - (text.length % 4)) % 4);
    const raw = atob((text + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  }

  async function currentSubscription() {
    const reg = await navigator.serviceWorker.ready;
    return reg.pushManager.getSubscription();
  }

  async function checkSubscription() {
    if (!secure || !supported) return;
    try {
      const sub = await currentSubscription();
      if (!sub) subscribed = false;
      else {
        const result = await send("push", "status", { endpoint: sub.endpoint });
        subscribed = !!(result.ok && result.data);
        if (!subscribed) {
          // known on the phone but not on the PC (e.g. new VAPID key): register again
          const again = await send("push", "subscribe", { subscription: sub.toJSON() });
          subscribed = again.ok;
        }
      }
    } catch (e) {
      subscribed = false;
    }
    render();
  }

  async function enable() {
    if (busy) return;
    busy = true;
    try {
      // must run directly from the tap, iOS only asks inside a user gesture
      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        toast("Benachrichtigungen sind nicht erlaubt. In den iPhone-Einstellungen unter Mitteilungen → LoLQPop einschalten.");
        return;
      }
      const key = (app.state.features.push || {}).public_key;
      const reg = await navigator.serviceWorker.ready;
      let sub = await reg.pushManager.getSubscription();
      if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) });
      const result = await send("push", "subscribe", { subscription: sub.toJSON() });
      subscribed = result.ok;
      if (result.ok) toast("Benachrichtigungen sind an.", "info");
    } catch (e) {
      toast("Push konnte nicht eingeschaltet werden: " + (e && e.message ? e.message : e));
    } finally {
      busy = false;
      render();
    }
  }

  async function disable() {
    try {
      const sub = await currentSubscription();
      if (sub) {
        await send("push", "unsubscribe", { endpoint: sub.endpoint });
        await sub.unsubscribe();
      }
      subscribed = false;
      toast("Benachrichtigungen auf diesem Handy aus.", "info");
    } catch (e) {
      toast("Ausschalten hat nicht geklappt.");
    }
    render();
  }

  function renderPush() {
    const push = (app.state && app.state.features.push) || {};
    const show = (id, on) => $(id).classList.toggle("hidden", !on);
    show("push-unavailable", !push.available);
    show("push-setup", push.available && !secure);
    show("push-homescreen", push.available && secure && !standalone);
    const ready = push.available && secure && standalone;
    show("push-ready", ready);
    if (ready) {
      if (!supported) {
        $("push-status").textContent = "Dieses iPhone kann keine Web-Benachrichtigungen (ab iOS 16.4).";
      } else if (subscribed === null) {
        $("push-status").textContent = "Prüfe …";
      } else {
        $("push-status").textContent = subscribed ? "✓ Benachrichtigungen sind auf diesem Handy an." : "Noch aus auf diesem Handy.";
      }
      show("btn-push-on", supported && subscribed === false);
      show("btn-push-test", subscribed === true);
      show("btn-push-off", subscribed === true);
    }
    $("push-devices").textContent = push.devices ? `Geräte mit Benachrichtigungen: ${push.devices}` : "";
    // a home screen app cannot install certificates or add itself: the setup runs in Safari
    show("push-safari", push.available && !secure && standalone);
  }

  $("btn-push-on").addEventListener("click", enable);
  $("btn-push-off").addEventListener("click", disable);
  $("btn-push-test").addEventListener("click", async () => {
    const result = await send("push", "test");
    if (result.ok) toast("Test gesendet – kommt gleich an.", "info");
  });
  for (const btn of document.querySelectorAll(".open-push")) {
    btn.addEventListener("click", () => {
      app.pushOpen = true;
      app.favsOpen = app.runesOpen = app.reportOpen = false;
      window.scrollTo(0, 0);
      render();
      checkSubscription();
    });
  }
  $("btn-push-back").addEventListener("click", () => {
    app.pushOpen = false;
    render();
  });

  return { renderPush };
})();
