// Minimal service worker: makes the app installable. Everything is live data,
// so requests go straight to the network (no offline cache).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
