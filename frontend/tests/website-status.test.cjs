// AUD-03 Phase 1: one website-status vocabulary; a missing URL is never "without website".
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

const ws = loadTypeScript("src/lib/website-status.ts");

test("legacy and current values map to the four states", () => {
  assert.equal(ws.normalizeWebsiteStatus("accessible"), "available");
  assert.equal(ws.normalizeWebsiteStatus("available"), "available");
  assert.equal(ws.normalizeWebsiteStatus("unavailable"), "unavailable");
  assert.equal(ws.normalizeWebsiteStatus("confirmed_absent"), "unavailable");
  assert.equal(ws.normalizeWebsiteStatus("inaccessible"), "inaccessible");
  assert.equal(ws.normalizeWebsiteStatus("missing"), "unknown");
  assert.equal(ws.normalizeWebsiteStatus(undefined), "unknown");
  assert.equal(ws.normalizeWebsiteStatus("junk"), "unknown");
});

test("labels never call an unknown website 'no website'", () => {
  assert.equal(ws.websiteStatusLabel("missing"), "Website status unknown");
  assert.equal(ws.websiteStatusLabel("inaccessible"), "Website could not be reached");
  assert.equal(ws.websiteStatusLabel("unavailable"), "Confirmed: no website");
});

test("fallback section needs a confirmed status for either eligible category", () => {
  assert.equal(ws.sectionFor({ has_email: true, website_status: "available" }), "WITH_WEBSITE_EMAIL");
  assert.equal(ws.sectionFor({ has_email: true, website_status: "unavailable" }), "WITHOUT_WEBSITE_EMAIL");
  for (const status of ["unknown", "inaccessible", "missing", undefined, ""]) {
    assert.equal(ws.sectionFor({ has_email: true, website_status: status }), "DISCARDED_NO_WEBSITE_EMAIL", String(status));
  }
  assert.equal(ws.sectionFor({ has_email: false, website_status: "available" }), "DISCARDED_NO_WEBSITE_EMAIL");
});

test("a section sent by the server is kept as is", () => {
  assert.equal(ws.sectionFor({ website_email_section: "WITHOUT_WEBSITE_EMAIL", has_email: true, website_status: "unavailable" }), "WITHOUT_WEBSITE_EMAIL");
});

test("AUD-03: a format check is never shown as a verified mailbox", () => {
  assert.equal(ws.emailStatusLabel("VALID"), "Format valid (mailbox not verified)");
  assert.equal(ws.emailStatusLabel("valid"), "Format valid (mailbox not verified)");
  assert.equal(ws.emailStatusLabel("VERIFIED"), "Verified");
  assert.equal(ws.emailStatusLabel("INVALID"), "Not usable");
  assert.equal(ws.emailStatusLabel(""), "Not checked yet");
  assert.equal(ws.emailStatusLabel(undefined), "Not checked yet");
});
