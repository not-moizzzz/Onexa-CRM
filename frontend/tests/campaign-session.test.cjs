// AUD-02 B7: campaign setup state survives a page refresh (sessionStorage).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const ts = require("typescript");
const Module = require("node:module");

const root = path.resolve(__dirname, "..");
function loadTypeScript(relativePath) {
  const source = fs.readFileSync(path.join(root, relativePath), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const loaded = new Module(path.join(root, relativePath), module);
  loaded.filename = path.join(root, relativePath);
  loaded.paths = Module._nodeModulePaths(root);
  loaded._compile(compiled, loaded.filename);
  return loaded.exports;
}

function fakeStorage() {
  const data = new Map();
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
    data,
  };
}

const session = loadTypeScript("src/lib/campaign-session.ts");

test.beforeEach(() => {
  global.window = { sessionStorage: fakeStorage() };
});
test.afterEach(() => {
  delete global.window;
});

test("a started session is read back after a reload", () => {
  session.startCampaignSession([3, 7], { keyword: "plumber", state: "Texas" });
  assert.deepEqual(session.readCampaignSession(), {
    lead_ids: [3, 7],
    search_criteria: { keyword: "plumber", state: "Texas" },
  });
});

test("updates merge campaign, phase and job into the session", () => {
  session.startCampaignSession([3, 7], null);
  session.updateCampaignSession({ campaign_id: "CAMPAIGN-1", campaign: { id: "CAMPAIGN-1", name: "Spring" }, phase: "emails" });
  session.updateCampaignSession({ job_id: "abc123" });
  session.updateCampaignSession({ job_id: null });
  const saved = session.readCampaignSession();
  assert.equal(saved.campaign_id, "CAMPAIGN-1");
  assert.deepEqual(saved.campaign, { id: "CAMPAIGN-1", name: "Spring" });
  assert.equal(saved.phase, "emails");
  assert.equal(saved.job_id, null);
  assert.deepEqual(saved.lead_ids, [3, 7]);
});

test("starting a new session replaces the previous campaign", () => {
  session.startCampaignSession([1], null);
  session.updateCampaignSession({ campaign: { id: "OLD", name: "Old" } });
  session.startCampaignSession([2], null);
  const saved = session.readCampaignSession();
  assert.deepEqual(saved.lead_ids, [2]);
  assert.equal(saved.campaign, undefined);
});

test("update without an open session does nothing; clear removes it", () => {
  session.updateCampaignSession({ campaign_id: "X" });
  assert.equal(session.readCampaignSession(), null);
  session.startCampaignSession([5], null);
  session.clearCampaignSession();
  assert.equal(session.readCampaignSession(), null);
});

test("corrupt or empty saved data is ignored", () => {
  window.sessionStorage.setItem(session.CAMPAIGN_SESSION_KEY, "{not json");
  assert.equal(session.readCampaignSession(), null);
  window.sessionStorage.setItem(session.CAMPAIGN_SESSION_KEY, JSON.stringify({ lead_ids: ["x", -1] }));
  assert.equal(session.readCampaignSession(), null);
});

test("works without a browser (server render)", () => {
  delete global.window;
  assert.equal(session.readCampaignSession(), null);
  session.startCampaignSession([1], null);
  session.clearCampaignSession();
});
