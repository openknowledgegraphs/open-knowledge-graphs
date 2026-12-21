/* Shared analytics helpers: event sending and a before-send filter that keeps
   typed search text out of the URLs sent to analytics. */
(() => {
  "use strict";
  const SAME_SITE_HOSTS = ["openknowledgegraphs.com", "www.openknowledgegraphs.com"];
  const MAX_STACK = 2000;
  const MASK = "_";

  /* Replace a non-empty q value with "_". Only "&", "#" or a line break ends the value,
     so typed text with spaces, quotes or brackets is masked whole. In an error message or
     stack this can mask more than the search (the rest of that line); that is intended. */
  const maskQuery = (value) => String(value).replace(/([?&#]q=)[^&#\r\n]+/g, "$1" + MASK);

  const isSameSite = (value) => {
    try {
      const host = new URL(value, window.location.href).hostname;
      return host === window.location.hostname || SAME_SITE_HOSTS.includes(host);
    } catch { return false; }
  };

  window.okgTrack = (name, payload) => {
    try {
      if (typeof window.umami?.track !== "function") return;
      window.umami.track(name, payload);
    } catch { /* Analytics must never block normal navigation. */ }
  };

  window.okgBeforeSend = (type, payload) => {
    try {
      if (!payload || typeof payload !== "object") return payload;
      const result = { ...payload };
      if (typeof result.url === "string") result.url = maskQuery(result.url);
      if (typeof result.referrer === "string" && isSameSite(result.referrer)) {
        result.referrer = maskQuery(result.referrer);
      }
      if (type === "error") {
        if (typeof result.message === "string") result.message = maskQuery(result.message);
        if (typeof result.stack === "string") result.stack = maskQuery(result.stack).slice(0, MAX_STACK);
      }
      return result;
    } catch { return payload; }
  };
})();
