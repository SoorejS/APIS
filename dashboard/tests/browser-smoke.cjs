/* Repeatable browser integration checks against a disposable, mocked backend. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { chromium } = require("playwright");
const { encode } = require("next-auth/jwt");
const root = path.resolve(__dirname, "../..");
const artifacts = path.join(root, ".test-artifacts");
fs.mkdirSync(artifacts, { recursive: true });
const output = fs.mkdtempSync(path.join(artifacts, "browser-"));
const secret = "ui-test-session-secret-only-" + "s".repeat(40);
const apiKey = "ui-test-api-key-only-" + "k".repeat(40);
const frontPort = process.env.APIS_UI_FRONTEND_PORT || "3018";
const backPort = process.env.APIS_UI_BACKEND_PORT || "8018";
const base = `http://localhost:${frontPort}`;
const backend = `http://127.0.0.1:${backPort}`;
const servers = [];
const results = [];
function start(command, args, cwd, name, env) {
  const fd = fs.openSync(path.join(output, name + ".log"), "w");
  const child = spawn(command, args, { cwd, windowsHide: true, env: { ...process.env, ...env }, stdio: ["ignore", fd, fd] });
  servers.push(child);
  child.on("error", error => results.push({ check: name, passed: false, error: error.message }));
  return child;
}
async function ready(url) {
  const until = Date.now() + 60000;
  while (Date.now() < until) {
    try { if ((await fetch(url)).ok) return; } catch { /* server starting */ }
    await new Promise(resolve => setTimeout(resolve, 300));
  }
  throw new Error("Fixture did not become ready: " + url);
}
async function check(name, fn) {
  try { const evidence = await fn(); results.push({ check: name, passed: true, evidence }); }
  catch (error) { results.push({ check: name, passed: false, error: error.stack }); throw error; }
}
(async () => {
  let browser;
  try {
    const python = process.env.APIS_TEST_PYTHON || (process.platform === "win32" ? path.join(root, "venv/Scripts/python.exe") : "python");
    start(python, ["-u", "backend/tests/ui_fixture_server.py"], root, "backend", { APIS_UI_FIXTURE_DIR: output, APIS_API_KEY: apiKey, APIS_UI_BACKEND_PORT: backPort });
    start(process.execPath, ["node_modules/next/dist/bin/next", "start", "-H", "0.0.0.0", "-p", frontPort], path.join(root, "dashboard"), "dashboard", {
      NEXTAUTH_SECRET: secret, NEXTAUTH_URL: base, APIS_API_KEY: apiKey, APIS_BACKEND_URL: backend,
      APIS_OPERATOR_EMAILS: "audit@localhost.invalid", GOOGLE_CLIENT_ID: "local-test-only", GOOGLE_CLIENT_SECRET: "local-test-only",
    });
    await Promise.all([ready(backend + "/health"), ready(base + "/login")]);
    const seed = JSON.parse(fs.readFileSync(path.join(output, "seed.json"), "utf8"));
    browser = await chromium.launch({ headless: true, ...(process.platform === "win32" ? { channel: "msedge" } : {}) });
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    await context.route("**/*", route => ["localhost", "127.0.0.1"].includes(new URL(route.request().url()).hostname) ? route.continue() : route.abort());
    const page = await context.newPage();
    let pageErrors = [], failedApis = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    page.on("response", response => { if (response.url().includes("/api/backend/") && response.status() >= 400) failedApis.push({ url: response.url(), status: response.status() }); });
    await check("unauthenticated_navigation_and_api", async () => {
      await page.goto(base + "/runtime");
      assert.equal(new URL(page.url()).pathname, "/login");
      assert.equal((await context.request.get(base + "/api/backend/v1/namespaces")).status(), 401);
      assert.equal((await fetch(backend + "/api/v1/namespaces")).status, 401);
      assert.equal((await fetch(backend + "/ready", { headers: { Authorization: `Bearer ${apiKey}` } })).status, 200);
    });
    const token = await encode({ token: { sub: "local-ui-audit", name: "UI Audit", email: "audit@localhost.invalid" }, secret });
    await context.addCookies([{ name: "next-auth.session-token", value: token, domain: "localhost", path: "/", httpOnly: true, sameSite: "Lax" }]);
    for (const route of ["", "runtime", "prompts", "canary", "drift", "failures", "evals", "optimize", "results"]) {
      await check("page_" + (route || "overview"), async () => {
        pageErrors = []; failedApis = [];
        const response = await page.goto(base + "/" + route);
        await page.waitForLoadState("networkidle");
        assert.equal(response.status(), 200); assert.notEqual(new URL(page.url()).pathname, "/login");
        assert.deepEqual(pageErrors, []); assert.deepEqual(failedApis, []);
        assert(!(await page.locator("body").innerText()).includes("Application error:"));
        return { headings: await page.locator("h1,h2").allTextContents() };
      });
    }
    await check("proxy_origin_and_operator_authorization", async () => {
      assert.equal((await context.request.post(base + "/api/backend/v1/namespaces", { headers: { Origin: "https://untrusted.invalid" }, data: { name: "forbidden" } })).status(), 403);
      const intruder = await browser.newContext();
      const invalid = await encode({ token: { email: "unlisted@localhost.invalid" }, secret });
      await intruder.addCookies([{ name: "next-auth.session-token", value: invalid, domain: "localhost", path: "/", httpOnly: true }]);
      assert.equal((await intruder.request.get(base + "/api/backend/v1/namespaces")).status(), 401);
      await intruder.close();
    });
    await check("structured_prompt_diff", async () => {
      await page.goto(base + "/prompts");
      await page.getByRole("button", { name: "View Details" }).first().click();
      await page.getByText("Be generic", { exact: true }).waitFor();
      await page.getByText("Be specific", { exact: true }).waitFor();
      assert.deepEqual(pageErrors, []);
      await page.screenshot({ path: path.join(output, "prompt-diff.png"), fullPage: true });
    });
    await check("benchmark_ui_contract", async () => {
      await page.goto(base + "/evals");
      const button = page.getByRole("button", { name: "Run Evaluation", exact: true });
      await button.waitFor();
      const response = page.waitForResponse(r => r.url().includes("/benchmarks/evaluate"));
      await button.click();
      const evaluation = await response;
      assert.equal(evaluation.status(), 200);
      const data = await evaluation.json();
      assert.equal(data.total_cases, 5); assert.equal(data.passed_cases, 0);
      assert.equal(data.prompt_version_id, seed.active_id);
      await page.getByText("0/5 cases passed", { exact: true }).waitFor();
      return { total: data.total_cases, passed: data.passed_cases };
    });
    await check("live_demo_and_durable_analysis", async () => {
      await page.goto(base + "/failures");
      await page.getByText("Live fixture pattern", { exact: true }).waitFor();
      assert.equal(await page.getByText("Demo fixture pattern", { exact: true }).count(), 0);
      await page.getByRole("button", { name: "Live data — view demo" }).click();
      await page.getByText("Demo fixture pattern", { exact: true }).waitFor();
      assert.equal(await page.getByText("Live fixture pattern", { exact: true }).count(), 0);
      assert(await page.getByRole("button", { name: "Run Analysis", exact: true }).isDisabled());
      await page.getByRole("button", { name: "Demo data — switch to live" }).click();
      const response = page.waitForResponse(r => r.url().endsWith("/failures/analyze"));
      await page.getByRole("button", { name: "Run Analysis", exact: true }).click();
      assert.equal((await response).status(), 202);
      await page.getByRole("status").filter({ hasText: "Analysis completed" }).waitFor({ timeout: 20000 });
      await page.reload();
      await page.getByRole("status").filter({ hasText: "Analysis completed" }).waitFor();
    });
    await check("optimizer_to_worker_to_observed_canary", async () => {
      await page.goto(base + "/optimize");
      const button = page.getByRole("button", { name: "Run Optimization Cycle", exact: true });
      const response = page.waitForResponse(r => r.url().endsWith("/v2/optimize") && r.request().method() === "POST");
      await button.click();
      const queued = await response;
      assert.equal(queued.status(), 202);
      const exp = await queued.json();
      await page.getByText("Experiment completed", { exact: true }).waitFor({ timeout: 30000 });
      await page.reload();
      await page.getByText("Experiment completed", { exact: true }).waitFor();
      const comparison = await context.request.get(base + `/api/backend/v2/optimize/${exp.id}/comparison`);
      assert.equal(comparison.status(), 200);
      const data = await comparison.json();
      assert.equal(data.baseline.benchmark_total, 5); assert.equal(data.candidates.length, 3); assert(data.selected_candidate);
      const versions = await (await context.request.get(base + `/api/backend/v1/namespaces/${seed.namespace_id}/versions`)).json();
      assert.equal(versions.find(v => v.status === "active").id, seed.active_id);
      await page.goto(base + "/results");
      await page.getByText("Baseline benchmark: 0/5. Holdout: 0/5.", { exact: true }).waitFor();
      return { experiment: exp.id, candidates: data.candidates.length, selected_status: data.selected_candidate.status, baseline_still_active: true };
    });
    await check("runtime_namespace_provider_filters", async () => {
      await page.goto(base + "/runtime");
      await page.getByRole("combobox").first().click();
      await page.getByRole("option", { name: "audit-ui", exact: true }).click();
      await page.waitForURL("**namespace_id=" + seed.namespace_id);
      await page.waitForLoadState("networkidle");
      assert(!(await page.locator("body").innerText()).includes("Failed to load"));
      const response = await context.request.get(base + `/api/backend/v1/dashboard/runtime?namespace_id=${seed.namespace_id}&provider=claude`);
      assert.equal(response.status(), 200);
    });
    await check("mobile_layout_font_and_navigation", async () => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(base + "/"); await page.waitForLoadState("networkidle");
      const dimensions = await page.evaluate(() => ({ viewport: innerWidth, body: document.body.scrollWidth, main: document.querySelector("main").clientWidth, family: getComputedStyle(document.body).fontFamily }));
      assert(dimensions.body <= 392); assert(dimensions.main >= 380); assert(dimensions.family.toLowerCase().includes("geist"));
      await page.getByRole("button", { name: "Open navigation", exact: true }).click();
      assert(await page.getByRole("button", { name: "Close navigation", exact: true }).isVisible());
      await page.getByRole("button", { name: "Close navigation", exact: true }).click();
      await page.screenshot({ path: path.join(output, "mobile-overview.png"), fullPage: true });
      return dimensions;
    });
  } catch (error) {
    if (!results.some(result => !result.passed)) results.push({ check: "harness", passed: false, error: error.stack });
    process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    for (const server of servers) server.kill();
    const report = { provenance: "Local fixture; mocked model inference and signed local test sessions; no real OAuth or paid providers", output, results };
    fs.writeFileSync(path.join(output, "results.json"), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  }
})();
