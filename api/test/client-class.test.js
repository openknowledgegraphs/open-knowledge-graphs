import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import { CLIENT_CLASSES, clientClass, userAgentClass } from "../src/client-class.js";

const MIGRATION = readFileSync(new URL("../migrations/0004_query_client_class.sql", import.meta.url), "utf8");
const LEGACY_SCHEMA = `CREATE TABLE queries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  query TEXT, category TEXT, type TEXT,
  path TEXT, results INTEGER, timestamp TEXT
);`;
const LEGACY_INSERT = "INSERT INTO queries (query, category, type, path, results, timestamp) VALUES (?, ?, ?, ?, ?, ?)";

function request(headers = {}) {
  return new Request("https://api.test/search?q=x", { headers });
}

test("user agents map to the fixed client classes, in rule order", () => {
  const cases = [
    ["okg-task22-verifier/1.0", "okg_publication_verifier"],
    ["okg-mcp/1.0.0 okg-task22-verifier", "okg_publication_verifier"],
    ["okg-mcp/1.0.0", "okg_mcp_server"],
    ["OKG-Publication-Verification/1.0", "okg_maintainer_agent"],
    ["okg-discovery-pilot", "okg_maintainer_agent"],
    ["Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-User/1.0)", "ai_assistant_fetch"],
    ["mcpregistry-bot/1.0", "mcp_registry"],
    ["python-httpx/0.28.1", "python_httpx"],
    ["node", "node_script"],
    ["curl/8.7.1", "other_http_tool"],
    ["Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "other_declared_bot"],
    ["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15", "browser_like"],
    ["Mozilla/5.0 (Linux; Android 10; CUBOT_X19) Chrome/120.0 Mobile Safari/537.36", "browser_like"],
    ["", "empty_ua"],
    ["SomethingElse/2", "unknown"],
    ["okg-task22-verifierx/1", "unknown"],
  ];
  for (const [ua, expected] of cases) assert.equal(userAgentClass(ua), expected, ua);
});

test("a declared X-OKG-Client maps onto the first-party classes, and the verifier wins over mcp", () => {
  assert.equal(clientClass(request({ "User-Agent": "okg-mcp/1.0.0", "X-OKG-Client": "mcp" })), "okg_mcp_server");
  assert.equal(clientClass(request({ "User-Agent": "okg-mcp/1.0.0 okg-task22-verifier", "X-OKG-Client": "mcp" })),
    "okg_publication_verifier");
  assert.equal(clientClass(request({ "User-Agent": "okg-mcp/1.0.0", "X-OKG-Client": "verifier" })),
    "okg_publication_verifier");
  assert.equal(clientClass(request({ "User-Agent": "python-httpx/0.28.1", "X-OKG-Client": "maintainer_agent" })),
    "okg_maintainer_agent");
  assert.equal(clientClass(request({ "User-Agent": "okg-discovery-pilot" })), "okg_maintainer_agent");
  assert.equal(clientClass(request({ "User-Agent": "python-httpx/0.28.1" })), "python_httpx");
  // Values outside the allowlist are ignored; the agent's class stands.
  assert.equal(clientClass(request({ "User-Agent": "curl/8", "X-OKG-Client": "Something <script>" })), "other_http_tool");
  assert.equal(clientClass(request({ "User-Agent": "curl/8", "X-OKG-Client": "api_direct" })), "other_http_tool");
  assert.equal(clientClass(request({ "X-OKG-Client": " MCP " })), "okg_mcp_server");
  assert.equal(clientClass(request()), "empty_ua");
});

test("clientClass never throws and only returns ids from the fixed list", () => {
  assert.equal(clientClass(undefined), "empty_ua");
  assert.equal(clientClass({}), "empty_ua");
  assert.equal(clientClass({ headers: { get() { throw new Error("bad"); } } }), "unknown");
  const raw = "custom-tool/9.9 (contact someone@example.org)";
  const label = clientClass(request({ "User-Agent": raw, "X-OKG-Client": raw }));
  assert.ok(CLIENT_CLASSES.includes(label));
  assert.ok(!label.includes("example.org"));
});

test("migration 0004 adds one nullable column to the existing table", () => {
  const db = new DatabaseSync(":memory:");
  db.exec(LEGACY_SCHEMA);
  db.prepare(LEGACY_INSERT).run("old", null, null, "/search", 3, "2026-12-01T00:00:00Z");
  db.exec(MIGRATION);
  const columns = db.prepare("PRAGMA table_info(queries)").all();
  const byName = Object.fromEntries(columns.map(column => [column.name, column]));
  assert.deepEqual(Object.keys(byName),
    ["id", "query", "category", "type", "path", "results", "timestamp", "client_class"]);
  assert.equal(byName.client_class.notnull, 0);
  assert.equal(byName.client_class.dflt_value, null);
  assert.equal(db.prepare("SELECT client_class FROM queries WHERE query = 'old'").get().client_class, null);
  // An older Worker's six-column insert still works after the migration.
  db.prepare(LEGACY_INSERT).run("older-worker", null, null, "/search", 1, "2026-12-02T00:00:00Z");
  assert.equal(db.prepare("SELECT client_class FROM queries WHERE query = 'older-worker'").get().client_class, null);
  db.close();
});

test("migration 0004 only alters the table and does not create it", () => {
  assert.doesNotMatch(MIGRATION, /CREATE\s+TABLE/i);
  const db = new DatabaseSync(":memory:");
  assert.throws(() => db.exec(MIGRATION), /no such table/);
  db.close();
});
