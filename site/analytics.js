/* Shared analytics helpers: event sending and a before-send filter that keeps
   typed search text out of the URLs sent to analytics. */
(() => {
  "use strict";
  const SAME_SITE_HOSTS = ["openknowledgegraphs.com", "www.openknowledgegraphs.com"];
  const MAX_STACK = 2000;
  const MASK = "_";

  /* Replace a non-empty q value with "_"; keep the key and every other part.
     In a URL only "&" or "#" ends the value; free text (messages, stacks) also stops at
     whitespace and quotes so the rest of the text survives. */
  const maskUrl = (value) => String(value).replace(/([?&#]q=)[^&#]+/g, "$1" + MASK);
  const maskText = (value) => String(value).replace(/([?&#]q=)[^&#\s"'<>]+/g, "$1" + MASK);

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
      if (typeof result.url === "string") result.url = maskUrl(result.url);
      if (typeof result.referrer === "string" && isSameSite(result.referrer)) {
        result.referrer = maskUrl(result.referrer);
      }
      if (type === "error") {
        if (typeof result.message === "string") result.message = maskText(result.message);
        if (typeof result.stack === "string") result.stack = maskText(result.stack).slice(0, MAX_STACK);
      }
      return result;
    } catch { return payload; }
  };
})();
