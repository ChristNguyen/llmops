// Capture the platform's web UIs with a throwaway headless Chrome (DevTools protocol).
// Run through scripts/screenshots.sh, which opens the tunnels and warms up traffic.
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const VIEWPORT = { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false };
const ROOT = process.env.LLMOPS_ROOT;
const OUTPUT = join(ROOT, "docs", "screenshots");
// Spinners and skeletons of the captured UIs; none may be present in a screenshot.
const BUSY = [
  "[aria-busy=true]", ".animate-spin", ".animate-pulse", ".ant-spin-spinning",
  ".ant-skeleton-active", "[aria-label='Panel loading bar']",
].join(", ");
// Requests older than this are long polls, not page content.
const LONG_POLL_MS = 15_000;
const URLS = {
  chat: "https://chat.llmops.localhost:8443",
  grafana: "https://grafana.llmops.localhost:8443",
  litellm: `http://127.0.0.1:${process.env.LITELLM_PORT}`,
  prometheus: `http://127.0.0.1:${process.env.PROMETHEUS_PORT}`,
  alertmanager: `http://127.0.0.1:${process.env.ALERTMANAGER_PORT}`,
};

const secret = async (name) => (await readFile(join(ROOT, ".secrets", name), "utf8")).trim();

/** Minimal DevTools protocol client bound to one page target. */
class Page {
  #socket;
  #session;
  #pending = new Map();
  #nextId = 0;
  #inFlight = new Map();

  static async open(endpoint) {
    const page = new Page();
    page.#socket = new WebSocket(endpoint);
    await new Promise((resolve, reject) => {
      page.#socket.addEventListener("open", resolve, { once: true });
      page.#socket.addEventListener("error", reject, { once: true });
    });
    page.#socket.addEventListener("message", (event) => page.#receive(JSON.parse(event.data)));
    const { targetId } = await page.send("Target.createTarget", { url: "about:blank" });
    const attached = await page.send("Target.attachToTarget", { targetId, flatten: true });
    page.#session = attached.sessionId;
    await page.send("Page.enable");
    await page.send("Network.enable");
    await page.send("Emulation.setDeviceMetricsOverride", VIEWPORT);
    return page;
  }

  #receive({ id, result, error, method, params }) {
    if (method === "Network.requestWillBeSent") {
      // Path only: query strings can carry session tokens.
      const { pathname } = new URL(params.request.url);
      this.#inFlight.set(params.requestId, { since: Date.now(), path: pathname });
    }
    if (method === "Network.loadingFinished" || method === "Network.loadingFailed") {
      this.#inFlight.delete(params.requestId);
    }
    const waiter = this.#pending.get(id);
    if (!waiter) return;
    this.#pending.delete(id);
    if (error) waiter.reject(new Error(error.message));
    else waiter.resolve(result);
  }

  send(method, params = {}) {
    const id = ++this.#nextId;
    this.#socket.send(JSON.stringify({ id, method, params, sessionId: this.#session }));
    return new Promise((resolve, reject) => this.#pending.set(id, { resolve, reject }));
  }

  async evaluate(expression) {
    const reply = await this.send("Runtime.evaluate", { expression, returnByValue: true });
    return reply.result?.value;
  }

  async goto(url) {
    await this.send("Page.navigate", { url });
    await sleep(1000);
    await this.waitFor("document.readyState === 'complete'", `load of ${url}`);
  }

  async waitFor(expression, what, timeoutMs = 60_000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      // Evaluation fails while a navigation is replacing the document.
      if (await this.evaluate(expression).catch(() => false)) return;
      await sleep(500);
    }
    throw new Error(`timed out waiting for ${what}`);
  }

  async type(selector, text) {
    const query = JSON.stringify(selector);
    await this.waitFor(`!!document.querySelector(${query})`, selector);
    await this.evaluate(`document.querySelector(${query}).focus()`);
    await this.send("Input.insertText", { text });
  }

  async press(key, keyCode) {
    const event = { key, code: key, windowsVirtualKeyCode: keyCode, text: "\r" };
    await this.send("Input.dispatchKeyEvent", { type: "keyDown", ...event });
    await this.send("Input.dispatchKeyEvent", { type: "keyUp", ...event });
  }

  /** Click the first button or link whose label matches; returns false if absent. */
  click(pattern) {
    return this.evaluate(`(() => {
      const target = [...document.querySelectorAll('button, a')]
        .find((node) => ${pattern}.test(node.innerText || node.ariaLabel || ''));
      target?.click();
      return Boolean(target);
    })()`);
  }

  #fetching() {
    return [...this.#inFlight.values()].find(({ since }) => Date.now() - since < LONG_POLL_MS);
  }

  /** Wait until nothing is fetched, no spinner is visible and the text stays unchanged. */
  async loaded(quietMs = 4000, timeoutMs = 120_000) {
    const probe = `(() => {
      // Only what the screenshot would show: off-screen scroll loaders do not count.
      const visible = (node) => {
        const box = node.getBoundingClientRect();
        const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
        return box.width > 8 && node.contains(hit);
      };
      const spinners = [...document.querySelectorAll(${JSON.stringify(BUSY)})];
      const labels = [...document.querySelectorAll('body *')]
        .filter((node) => !node.children.length && /^\\s*Loading/.test(node.textContent));
      const found = [...spinners, ...labels].find(visible);
      const busy = found ? String(found.className) + ' ' + found.textContent.slice(0, 80) : '';
      return { busy, text: document.body.innerText };
    })()`;
    const deadline = Date.now() + timeoutMs;
    let previous = "";
    let quietSince = Date.now();
    let reason = "";
    while (Date.now() - quietSince < quietMs) {
      if (Date.now() > deadline) throw new Error(`still loading at the deadline: ${reason}`);
      const state = await this.evaluate(probe).catch(() => undefined);
      const request = this.#fetching();
      const changed = state?.text !== previous;
      if (!state || state.busy || changed || request) {
        reason = state?.busy || (request ? `request ${request.path}` : "text keeps changing");
        [previous, quietSince] = [state?.text, Date.now()];
      }
      await sleep(500);
    }
  }

  resize(height) {
    return this.send("Emulation.setDeviceMetricsOverride", { ...VIEWPORT, height });
  }

  async shot(name, directory = OUTPUT) {
    const { data } = await this.send("Page.captureScreenshot", { format: "png" });
    const file = join(directory, `${name}.png`);
    await writeFile(file, Buffer.from(data, "base64"));
    console.log(`[llmops] saved ${file}`);
  }
}

async function captureChat(page) {
  await page.goto(URLS.chat);
  await page.loaded(2000);
  await page.click("/keycloak/i");
  await page.type("#username", "alice");
  await page.type("#password", await secret("kc-user-alice-password"));
  await page.evaluate("document.querySelector('#kc-login').click()");
  await page.waitFor("!!document.querySelector('#chat-input')", "the chat box");
  // A temporary chat keeps the user's history out of the picture and adds nothing to it.
  await page.goto(`${URLS.chat}/?temporary-chat=true`);
  await page.waitFor("!!document.querySelector('#chat-input')", "the temporary chat");
  await page.loaded();
  await page.click("/let's go/i");
  await page.type("#chat-input", "Explain in three short sentences why a KV cache matters for LLM inference.");
  await page.press("Enter", 13);
  await page.waitFor(
    "!!document.querySelector('[aria-label=Regenerate], .copy-response-button')",
    "the finished answer",
    180_000,
  );
  await page.loaded();
  await page.shot("01-chat-gpu-answer");
  await page.evaluate("document.querySelector('[id^=model-selector]')?.click()");
  await page.loaded(2000);
  await page.shot("02-chat-model-list");
}

async function captureGrafana(page) {
  await page.goto(`${URLS.grafana}/login`);
  await page.type("input[name=user]", "admin");
  await page.type("input[name=password]", await secret("grafana-admin-password"));
  await page.press("Enter", 13);
  await page.waitFor("!location.pathname.startsWith('/login')", "the Grafana session");
  // Viewport heights that fit every panel of each dashboard.
  const dashboards = [["overview", "03", 1020], ["gateway", "04", 1620], ["inference", "05", 1310]];
  for (const [name, order, height] of dashboards) {
    await page.resize(height);
    await page.goto(`${URLS.grafana}/d/llmops-${name}?kiosk&from=now-15m&to=now`);
    await page.loaded(6000);
    await page.shot(`${order}-grafana-${name}`);
  }
  await page.resize(VIEWPORT.height);
}

async function captureLiteLlm(page) {
  await page.goto(`${URLS.litellm}/ui/`);
  await page.type("input[type=password]", await secret("litellm-master-key"));
  await page.type("input:not([type=password]):not([type=checkbox])", "admin");
  await page.evaluate("document.querySelector('input[type=password]').focus()");
  await page.press("Enter", 13);
  await page.waitFor("!location.pathname.includes('login')", "the admin session");
  await page.loaded();
  const views = {
    "06-litellm-teams": "/^\\s*Teams\\s*$/",
    "07-litellm-models": "/Models \\+ Endpoints/",
    "08-litellm-usage": "/^\\s*Usage\\s*$/",
  };
  for (const [name, label] of Object.entries(views)) {
    if (!(await page.click(label))) throw new Error(`no menu entry for ${name}`);
    await sleep(1000);
    await page.loaded();
    await page.shot(name);
  }
}

async function captureMonitoring(page) {
  const query = new URLSearchParams({
    "g0.expr": "sum by (job) (rate(llamacpp:tokens_predicted_total[1m]))",
    "g0.tab": "graph",
    "g0.range_input": "15m",
  });
  await page.goto(`${URLS.prometheus}/query?${query}`);
  await page.loaded();
  await page.shot("09-prometheus-tokens");
  await page.goto(`${URLS.alertmanager}/#/alerts`);
  await page.loaded();
  await page.shot("10-alertmanager");
}

async function launchChrome(profile) {
  const chrome = spawn(CHROME, [
    "--headless=new",
    "--remote-debugging-port=0",
    `--user-data-dir=${profile}`,
    "--host-resolver-rules=MAP *.llmops.localhost 127.0.0.1",
    // The platform CA is private; this profile only ever visits local addresses.
    "--ignore-certificate-errors",
    "--use-mock-keychain",
    "--password-store=basic",
    "--no-first-run",
    "--disable-background-networking",
    "--disable-sync",
    "about:blank",
  ], { stdio: "ignore" });
  const portFile = join(profile, "DevToolsActivePort");
  for (let attempt = 0; attempt < 60; attempt += 1) {
    const content = await readFile(portFile, "utf8").catch(() => "");
    const [port, path] = content.split("\n");
    if (path) return { chrome, endpoint: `ws://127.0.0.1:${port}${path}` };
    await sleep(500);
  }
  chrome.kill();
  throw new Error("Chrome did not open its debugging port");
}

async function main() {
  await mkdir(OUTPUT, { recursive: true });
  const profile = await mkdtemp(join(tmpdir(), "llmops-shots-"));
  const { chrome, endpoint } = await launchChrome(profile);
  const exited = new Promise((resolve) => chrome.once("exit", resolve));
  const failures = [];
  try {
    const page = await Page.open(endpoint);
    const all = { chat: captureChat, grafana: captureGrafana, litellm: captureLiteLlm,
      monitoring: captureMonitoring };
    const wanted = process.argv.slice(2);
    for (const capture of wanted.length ? wanted.map((name) => all[name]) : Object.values(all)) {
      await capture(page).catch(async (error) => {
        failures.push(`${capture.name}: ${error.message}`);
        await page.shot(`llmops-failed-${capture.name}`, tmpdir());
      });
    }
  } finally {
    chrome.kill();
    await exited;
    await rm(profile, { recursive: true, force: true, maxRetries: 5 });
  }
  if (failures.length > 0) throw new Error(failures.join("; "));
}

await main();
