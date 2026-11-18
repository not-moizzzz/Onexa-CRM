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

test("directory analysis is offered only to no-URL businesses with usable email", () => {
  const { canAnalyzeDirectoryLead } = loadTypeScript("src/lib/directoryIntelligence.ts");
  assert.equal(canAnalyzeDirectoryLead({ has_website: false, business_lead_type: "EMAIL" }), true);
  assert.equal(canAnalyzeDirectoryLead({ has_website: false, business_lead_type: "EMAIL", draft_eligible: false }), false);
  assert.equal(canAnalyzeDirectoryLead({ has_website: true, business_lead_type: "EMAIL" }), false);
  assert.equal(canAnalyzeDirectoryLead({ has_website: false, business_lead_type: "WEBSITE" }), false);
  assert.equal(canAnalyzeDirectoryLead({ has_website: false, business_lead_type: "DISCARDED" }), false);
});

test("analysis API sends a saved lead ID to the directory endpoint", async () => {
  process.env.NEXT_PUBLIC_API_BASE_URL = "http://crm.test";
  const { api } = loadTypeScript("src/lib/api.ts");
  const originalFetch = global.fetch;
  let request;
  global.fetch = async (url, options) => {
    request = { url: String(url), options };
    return new Response(JSON.stringify({ accepted: true }), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  try {
    const response = await api.analyzeDirectoryLead(42);
    assert.deepEqual(response, { accepted: true });
    assert.equal(request.url, "http://crm.test/api/website-outreach/leads/42/analyze");
    assert.equal(request.options.method, "POST");
    assert.deepEqual(JSON.parse(request.options.body), { notes: "" });
  } finally {
    global.fetch = originalFetch;
  }
});
