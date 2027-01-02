// Client class for the search log: one short, fixed label per logged search,
// derived from the request at log time. Only the label is returned; the raw
// user agent and header values never leave this module.
//
// Both inputs are self-reported by the caller. The User-Agent and the optional
// X-OKG-Client header are claims: anyone can send them. The label is for
// counting traffic, not for trust, and nothing in the Worker changes its
// behaviour because of it.
//
// The ids follow the API caller ids used for the edge-request counts, in the
// same rule order, so the D1 column and those counts share names. The list is
// deliberately short: the named crawler, link-preview, SEO and uptime-monitor
// lists are not copied, and anything not named falls through to a generic
// class.

export const CLIENT_CLASSES = [
  "okg_publication_verifier",
  "okg_maintainer_agent",
  "okg_mcp_server",
  "ai_assistant_fetch",
  "mcp_registry",
  "python_httpx",
  "node_script",
  "other_http_tool",
  "other_declared_bot",
  "browser_like",
  "empty_ua",
  "unknown",
];

// First-party classes, strongest first. A declared X-OKG-Client value maps onto
// the same ids. The verifier ranks above the MCP server because its in-process
// MCP checks send the MCP server's agent and header with the verifier name added.
const FIRST_PARTY_RANK = ["okg_publication_verifier", "okg_maintainer_agent", "okg_mcp_server"];
const DECLARED_CLIENTS = new Map([
  ["verifier", "okg_publication_verifier"],
  ["maintainer_agent", "okg_maintainer_agent"],
  ["mcp", "okg_mcp_server"],
]);

const VERIFIER_NAMES = ["okg-task22-verifier"];
const MAINTAINER_PRODUCTS = new Set([
  "okg-discovery-pilot",
  "okg-live-admission-verification",
  "okg-publication-verification",
]);
const AI_ASSISTANT_NAMES = ["Claude-User", "ChatGPT-User", "Perplexity-User", "MistralAI-User", "Gemini-User"];
const OTHER_HTTP_PRODUCTS = new Set([
  "curl", "wget", "python-requests", "python-urllib", "aiohttp", "go-http-client", "java",
  "okhttp", "axios", "node-fetch", "undici", "got", "libwww-perl", "httpie", "postmanruntime",
  "insomnia", "deno", "bun", "ruby", "php", "guzzlehttp", "reqwest", "rust-reqwest", "dart",
]);

const BOT_WORD = /(?:bot|crawler|spider)(?=[/;)\s]|$)/i;
const BOT_WORD_SLASH = /(?:bot|crawler|spider)\//i;

function escape(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function namePattern(names) {
  const alternatives = [...names].sort((a, b) => b.length - a.length).map(escape).join("|");
  return new RegExp(`(?<![A-Za-z0-9_])(?:${alternatives})(?![A-Za-z0-9_])`, "i");
}

const VERIFIER_PATTERN = namePattern(VERIFIER_NAMES);
const AI_ASSISTANT_PATTERN = namePattern(AI_ASSISTANT_NAMES);

function productToken(ua) {
  return ua.split(/[/\s;()]/, 1)[0].toLowerCase();
}

function isBrowserLike(ua) {
  return ua.startsWith("Mozilla/") || ua.startsWith("Opera/");
}

function declaresBot(ua) {
  if (isBrowserLike(ua) && !ua.toLowerCase().includes("compatible")) return BOT_WORD_SLASH.test(ua);
  return BOT_WORD.test(ua);
}

export function userAgentClass(userAgent) {
  const ua = String(userAgent || "").trim();
  if (!ua) return "empty_ua";
  const product = productToken(ua);
  if (VERIFIER_PATTERN.test(ua)) return "okg_publication_verifier";
  if (product.startsWith("okg-mcp")) return "okg_mcp_server";
  if (MAINTAINER_PRODUCTS.has(product)) return "okg_maintainer_agent";
  if (AI_ASSISTANT_PATTERN.test(ua)) return "ai_assistant_fetch";
  if (product === "mcpregistry-bot") return "mcp_registry";
  if (product === "python-httpx") return "python_httpx";
  if (product === "node") return "node_script";
  if (OTHER_HTTP_PRODUCTS.has(product)) return "other_http_tool";
  if (declaresBot(ua)) return "other_declared_bot";
  if (isBrowserLike(ua)) return "browser_like";
  return "unknown";
}

// Maps a declared X-OKG-Client value to a first-party class, or null. Values
// outside the allowlist are ignored.
function declaredClass(value) {
  return DECLARED_CLIENTS.get(String(value || "").trim().toLowerCase()) || null;
}

// Returns one id from CLIENT_CLASSES. Never throws, including without a request.
// The agent's class is used unless the agent or the declared header names a
// first-party client; then the highest-ranked first-party class wins.
export function clientClass(request) {
  let ua = "";
  let declared = null;
  try {
    ua = request?.headers?.get?.("User-Agent") || "";
    declared = declaredClass(request?.headers?.get?.("X-OKG-Client"));
  } catch {
    return "unknown";
  }
  const fromAgent = userAgentClass(ua);
  for (const id of FIRST_PARTY_RANK) {
    if (fromAgent === id || declared === id) return id;
  }
  return fromAgent;
}
