// 배너용 안경 렌더: node docs/media/banner/render-glasses.mjs  →  docs/media/banner/glasses.png (1100×620, 배경 투명)
// 이 폴더를 로컬 서버로 띄우고 glasses.html 을 연 뒤 모델을 다 불러오면 캡처한다. model.glb 가 있어야 한다 (glasses.html 주석)
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { extname, join } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
const DIR = fileURLToPath(new URL(".", import.meta.url));
const QUERY = "ay=0.5&ax=0.14&dist=1.95", OUT = join(DIR, "glasses.png"), W = "1100", H = "620";
const T = { ".html": "text/html", ".glb": "model/gltf-binary", ".png": "image/png" };
const srv = createServer((q, s) => { const p = decodeURIComponent(q.url.split("?")[0]); try { const b = readFileSync(join(DIR, p)); s.writeHead(200, { "Content-Type": T[extname(p)] || "application/octet-stream" }); s.end(b); } catch { s.writeHead(404); s.end(); } }).listen(9877);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const prof = mkdtempSync(join(tmpdir(), "glb-"));
const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", ["--headless=new", "--remote-debugging-port=9338", "--hide-scrollbars", `--user-data-dir=${prof}`, "about:blank"], { stdio: "ignore" });
let t; for (let i = 0; i < 40 && !t; i++) { await sleep(250); try { t = (await (await fetch("http://127.0.0.1:9338/json")).json()).find((x) => x.type === "page"); } catch {} }
const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise((r) => (ws.onopen = r));
let id = 0; const wait = {}; ws.onmessage = (m) => { const x = JSON.parse(m.data); if (x.id && wait[x.id]) { wait[x.id](x); delete wait[x.id]; } };
const send = (method, params = {}) => new Promise((r) => { const n = ++id; wait[n] = r; ws.send(JSON.stringify({ id: n, method, params })); });
const ev = async (e) => (await send("Runtime.evaluate", { expression: e, returnByValue: true, awaitPromise: true })).result?.result?.value;
await send("Emulation.setDeviceMetricsOverride", { width: +W, height: +H, deviceScaleFactor: 1, mobile: false });
await send("Emulation.setDefaultBackgroundColorOverride", { color: { r: 0, g: 0, b: 0, a: 0 } });
await send("Page.navigate", { url: `http://127.0.0.1:9877/glasses.html?${QUERY}` });
for (let i = 0; i < 80 && !(await ev("!!window.ready")); i++) await sleep(250);
console.log(JSON.stringify(await ev("window.info || window.err || null")));
await sleep(300);
const s = await send("Page.captureScreenshot", { format: "png" }); writeFileSync(OUT, Buffer.from(s.result.data, "base64"));
ws.close(); chrome.kill(); srv.close(); setTimeout(() => { rmSync(prof, { recursive: true, force: true }); process.exit(0); }, 300);
