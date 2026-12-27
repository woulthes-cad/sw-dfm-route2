#!/usr/bin/env node
/**
 * Local Headless Verification Script for Route 2 Offline Dashboard (swagent_dashboard.html)
 * Zero external dependencies: uses built-in Node.js modules + local Microsoft Edge (CDP).
 */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import os from "node:os";
import net from "node:net";
import http from "node:http";
import { spawn } from "node:child_process";
import { pathToFileURL, fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const HTML_PATH = path.join(__dirname, "swagent_dashboard.html");

function fail(msg) {
  console.error("[FAIL]", msg);
  process.exit(1);
}

function pass(msg) {
  console.log("[PASS]", msg);
}

// 1. Static checks: file existence, offline purity, JS syntax
if (!fs.existsSync(HTML_PATH)) {
  fail("Missing HTML file: " + HTML_PATH);
}
const html = fs.readFileSync(HTML_PATH, "utf8");

// Check no external CDN / URLs (ignore SVG XML namespace)
const cleanedHtml = html.replace(/http:\/\/www\.w3\.org\/2000\/svg/g, "");
const externalUrlMatches = cleanedHtml.match(/https?:\/\/[^\s"'<>]+/gi) || [];
if (externalUrlMatches.length > 0) {
  fail("External URLs detected (violates 100% offline rule): " + externalUrlMatches.join(", "));
}
pass("Offline purity check passed (0 external CDN/API URLs)");

// Extract and compile all <script> tags
const scriptRegex = /<script\b[^>]*>([\s\S]*?)<\/script>/gi;
let match;
let scriptCount = 0;
while ((match = scriptRegex.exec(html)) !== null) {
  scriptCount++;
  try {
    new vm.Script(match[1], { filename: `inline-script-${scriptCount}.js` });
  } catch (err) {
    fail(`Syntax error in inline script #${scriptCount}: ${err.message}`);
  }
}
if (scriptCount === 0) fail("No <script> block found in HTML");
pass(`JS syntax compilation check passed (${scriptCount} script block)`);

// 2. Locate local Chromium/Edge binary
function findBrowser() {
  const candidates = [
    path.join(process.env["ProgramFiles(x86)"] || "C:\\Program Files (x86)", "Microsoft\\Edge\\Application\\msedge.exe"),
    path.join(process.env["ProgramFiles"] || "C:\\Program Files", "Microsoft\\Edge\\Application\\msedge.exe"),
    path.join(process.env["ProgramFiles"] || "C:\\Program Files", "Google\\Chrome\\Application\\chrome.exe"),
    path.join(process.env["ProgramFiles(x86)"] || "C:\\Program Files (x86)", "Google\\Chrome\\Application\\chrome.exe"),
    path.join(process.env["LocalAppData"] || "", "Google\\Chrome\\Application\\chrome.exe")
  ];
  return candidates.find((p) => p && fs.existsSync(p)) || null;
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
    srv.on("error", reject);
  });
}

function httpGetJson(url) {
  return new Promise((resolve, reject) => {
    http.get(url, (res) => {
      let body = "";
      res.on("data", (c) => (body += c));
      res.on("end", () => {
        try {
          resolve(JSON.parse(body));
        } catch (e) {
          reject(e);
        }
      });
    }).on("error", reject);
  });
}

async function waitForDebuggerTarget(port, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const targets = await httpGetJson(`http://127.0.0.1:${port}/json/list`);
      const page = targets.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) return page.webSocketDebuggerUrl;
    } catch (_) {}
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error("Timed out waiting for headless browser CDP endpoint");
}

function createCdpClient(wsUrl) {
  return new Promise((resolve, reject) => {
    if (typeof globalThis.WebSocket !== "function") {
      return reject(new Error("Node.js built-in WebSocket is unavailable (requires Node 21+)"));
    }
    const ws = new globalThis.WebSocket(wsUrl);
    let nextId = 1;
    const pending = new Map();
    const listeners = [];

    ws.addEventListener("open", () => {
      resolve({
        send(method, params = {}) {
          return new Promise((res, rej) => {
            const id = nextId++;
            pending.set(id, { res, rej });
            ws.send(JSON.stringify({ id, method, params }));
          });
        },
        onEvent(fn) {
          listeners.push(fn);
        },
        close() {
          try { ws.close(); } catch (_) {}
        }
      });
    });

    ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (msg.id && pending.has(msg.id)) {
        const { res, rej } = pending.get(msg.id);
        pending.delete(msg.id);
        if (msg.error) rej(new Error(msg.error.message || JSON.stringify(msg.error)));
        else res(msg.result);
      } else if (msg.method) {
        listeners.forEach((fn) => fn(msg));
      }
    });

    ws.addEventListener("error", (err) => reject(err));
  });
}

async function runHeadlessBrowserCheck() {
  const browserPath = findBrowser();
  if (!browserPath) {
    fail("No local Edge/Chrome executable found for headless runtime verification");
  }

  const port = await getFreePort();
  const tmpProfile = fs.mkdtempSync(path.join(os.tmpdir(), "r2-dash-verify-"));
  const fileUrl = pathToFileURL(HTML_PATH).href;

  const proc = spawn(
    browserPath,
    [
      "--headless=new",
      "--disable-gpu",
      "--no-first-run",
      "--no-default-browser-check",
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${tmpProfile}`,
      "about:blank"
    ],
    { stdio: "ignore" }
  );

  const consoleErrors = [];
  const pageExceptions = [];

  try {
    const wsUrl = await waitForDebuggerTarget(port);
    const cdp = await createCdpClient(wsUrl);

    cdp.onEvent((ev) => {
      if (ev.method === "Runtime.exceptionThrown") {
        const desc = ev.params?.exceptionDetails?.exception?.description || ev.params?.exceptionDetails?.text || "Unknown exception";
        pageExceptions.push(desc);
      }
      if (ev.method === "Runtime.consoleAPICalled" && ev.params?.type === "error") {
        const text = (ev.params.args || []).map((a) => a.value ?? a.description ?? "").join(" ");
        consoleErrors.push(text);
      }
      if (ev.method === "Log.entryAdded" && ev.params?.entry?.level === "error") {
        consoleErrors.push(ev.params.entry.text || "Log error");
      }
    });

    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("Log.enable");

    const loadPromise = new Promise((resolve) => {
      cdp.onEvent((ev) => {
        if (ev.method === "Page.loadEventFired") resolve();
      });
    });

    await cdp.send("Page.navigate", { url: fileUrl });
    await Promise.race([loadPromise, new Promise((r) => setTimeout(r, 6000))]);
    await new Promise((r) => setTimeout(r, 500));

    async function evalJs(expression) {
      const res = await cdp.send("Runtime.evaluate", {
        expression,
        returnByValue: true,
        awaitPromise: true
      });
      if (res.exceptionDetails) {
        throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text);
      }
      return res.result?.value;
    }

    // Verify initial render
    const initialCheck = await evalJs(`(() => {
      const kpis = {
        total: document.getElementById("kpiTotalParts")?.textContent,
        pass: document.getElementById("kpiPassCount")?.textContent,
        zeroDrift: document.getElementById("kpiZeroDrift")?.textContent,
        avgRed: document.getElementById("kpiAvgReduction")?.textContent,
        avgAlert: document.getElementById("kpiAvgAlertCut")?.textContent,
        setupCut: document.getElementById("kpiTotalSetupCut")?.textContent,
        cost: document.getElementById("kpiTotalCost")?.textContent
      };
      const partItems = document.querySelectorAll(".part-item").length;
      const auditRows = document.querySelectorAll(".audit-table tbody tr").length;
      const hasImg = !!document.getElementById("mainViewerImg");
      return { kpis, partItems, auditRows, hasImg };
    })()`);

    if (initialCheck.partItems !== 6) fail(`Expected 6 mock parts rendered, got ${initialCheck.partItems}`);
    if (initialCheck.auditRows < 1) fail("Expected feature audit table rows to render");
    if (!initialCheck.hasImg) fail("Expected mock visual comparison SVG image to render");
    pass(`Headless DOM render check passed (parts=${initialCheck.partItems}, auditRows=${initialCheck.auditRows}, totalCost=${initialCheck.kpis.cost})`);

    // Verify interactive anomaly-only filter toggle
    const anomalyCheck = await evalJs(`(() => {
      const btn = document.getElementById("btnAnomalyOnly");
      btn.click();
      const filteredCount = document.querySelectorAll(".part-item").length;
      btn.click(); // toggle back off
      const restoredCount = document.querySelectorAll(".part-item").length;
      return { filteredCount, restoredCount };
    })()`);
    if (anomalyCheck.filteredCount <= 0 || anomalyCheck.filteredCount >= anomalyCheck.restoredCount) {
      fail(`Anomaly filter did not narrow list as expected: ${JSON.stringify(anomalyCheck)}`);
    }
    pass(`Anomaly-only filter interaction passed (${anomalyCheck.restoredCount} -> ${anomalyCheck.filteredCount} parts)`);

    // Verify missing-field / sparse JSON resilience (must not crash)
    const sparseCheck = await evalJs(`(() => {
      window.__ROUTE2_DASHBOARD__.loadRawParts([
        { part_id: "sparse_minimal_only_id" },
        { name: "partial_metrics", status: "ROLLED_BACK", before_alerts: "5", after_alerts: "5", features: [{}] },
        {}
      ], "sparse_test.json");
      return {
        rendered: document.querySelectorAll(".part-item").length,
        totalKpi: document.getElementById("kpiTotalParts")?.textContent
      };
    })()`);
    if (sparseCheck.rendered !== 3 || sparseCheck.totalKpi !== "3") {
      fail(`Sparse JSON resilience check failed: ${JSON.stringify(sparseCheck)}`);
    }
    pass("Sparse/missing-field JSON resilience check passed (0 crashes)");

    // Verify real v1.1 combined_33_summary_v1_1.json load + CNY & Lathe/Multibody display
    const v11Path = path.resolve(__dirname, "..", "benchmarks", "results", "v1_1_b5992cf.json");
    if (!fs.existsSync(v11Path)) {
      fail(`Missing v1.1 summary JSON: ${v11Path}`);
    }
    const v11Raw = fs.readFileSync(v11Path, "utf8");
    const v11Check = await evalJs(`(() => {
      const data = ${v11Raw};
      window.__ROUTE2_DASHBOARD__.loadSummaryJson(data, "combined_33_summary_v1_1.json");
      return {
        rendered: document.querySelectorAll(".part-item").length,
        totalKpi: document.getElementById("kpiTotalParts")?.textContent,
        totalSub: document.getElementById("kpiTotalSub")?.textContent,
        passKpi: document.getElementById("kpiPassCount")?.textContent,
        passSub: document.getElementById("kpiPassSub")?.textContent,
        zeroDrift: document.getElementById("kpiZeroDrift")?.textContent,
        costKpi: document.getElementById("kpiTotalCost")?.textContent,
        costSub: document.getElementById("kpiTotalCostSub")?.textContent,
        hasUsdInBody: /\\bUSD\\b/.test(document.body.innerText || "")
      };
    })()`);
    if (v11Check.rendered !== 23) fail(`Expected 23 blind-tested parts, got ${v11Check.rendered}`);
    if (v11Check.totalKpi !== "33 → 30") fail(`Expected totalKpi '33 → 30', got ${v11Check.totalKpi}`);
    if (!v11Check.totalSub.includes("Lathe (1)") || !v11Check.totalSub.includes("Multibody (2)")) {
      fail(`Expected Lathe (1) / Multibody (2) in totalSub, got: ${v11Check.totalSub}`);
    }
    if (v11Check.passKpi !== "23/23" || !v11Check.passSub.includes("100.0%")) {
      fail(`Expected 23/23 (100.0%), got: ${v11Check.passKpi} / ${v11Check.passSub}`);
    }
    if (!v11Check.costKpi.startsWith("¥") || v11Check.hasUsdInBody) {
      fail(`Currency check failed (CNY expected, no USD): ${JSON.stringify(v11Check)}`);
    }
    pass(`Real v1.1 JSON load check passed (total=${v11Check.totalKpi}, pass=${v11Check.passKpi}, sub='${v11Check.totalSub}', cost=${v11Check.costKpi}, USD=0)`);

    cdp.close();

    if (pageExceptions.length > 0) {
      fail("Uncaught page exceptions:\n" + pageExceptions.join("\n"));
    }
    if (consoleErrors.length > 0) {
      fail("Console errors:\n" + consoleErrors.join("\n"));
    }
    pass("Zero console errors & zero uncaught runtime exceptions confirmed");
  } finally {
    try { proc.kill(); } catch (_) {}
    setTimeout(() => {
      try { fs.rmSync(tmpProfile, { recursive: true, force: true }); } catch (_) {}
    }, 300);
  }
}

runHeadlessBrowserCheck()
  .then(() => {
    console.log("\nALL VERIFICATION CHECKS PASSED.");
    process.exit(0);
  })
  .catch((err) => {
    fail(err.stack || err.message || String(err));
  });
