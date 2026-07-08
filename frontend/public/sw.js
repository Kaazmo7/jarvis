// Minimal service worker — exists only to satisfy the browser's PWA install
// criteria (Chrome won't offer "Install app" without a registered SW that has
// a fetch handler). Deliberately no caching: Jarvis is useless offline (the
// backend is unreachable), so the fetch handler is a pass-through.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
