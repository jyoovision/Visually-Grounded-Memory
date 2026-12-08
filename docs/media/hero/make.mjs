// 대표 GIF의 프레임을 만든다 (make.sh가 부른다).
//   node make.mjs <빌드 폴더> <clip_id> <데이터 폴더>
// 1) 기억(memory.json, scene.json, demo.json)과 받아 적기(transcript.json)에서 data.json을 만든다
// 2) 모의 CNC(서버 :8000)를 MDI 누르기 전·후로 캡처한다
// 3) hero.html의 render(t)를 시각마다 불러 화면을 캡처한다 → <빌드 폴더>/frames/0000.jpg …
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname, join } from "node:path";

const [BUILD, CLIP, DATA] = process.argv.slice(2);
const FPS = 15, W = 1200, H = 600;  // GIF 크기와 부드러움 사이
const SERVER = "http://127.0.0.1:8000";
const read = (path) => JSON.parse(readFileSync(path, "utf8"));

// ---- 1. 기억 → data.json ----
const memory = read(join(DATA, "memories", CLIP, "memory.json"));
const scene = read(join(DATA, "memories", CLIP, "scene.json"));
const demo = read(join(DATA, "memories", CLIP, "demo.json"));
const transcript = read(join(DATA, "clips", CLIP, "transcript.json"));
const names = Object.fromEntries(scene.objects.map((o) => [o.id, o.name]));
const words = transcript.segments.flatMap((s) => s.words.map((w) => ({ text: w.text.trim(), start: w.start, end: w.end })));
const steps = memory.steps.map((s) => {
  const r = s.references[0];
  return { said: r.said, time: r.time, box: r.box, frame: r.frame.split("/").pop(), object: names[r.object_id] || r.said,
           instruction: s.instruction, say: demo.say[s.id] || s.instruction };
});

// ---- Chrome (CDP) ----
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-port=9335", "--hide-scrollbars", "--autoplay-policy=no-user-gesture-required",
  `--user-data-dir=${BUILD}/profile`, "about:blank"], { stdio: "ignore" });
let target;
for (let i = 0; i < 40 && !target; i++) {
  await sleep(250);
  try { target = (await (await fetch("http://127.0.0.1:9335/json")).json()).find((t) => t.type === "page"); } catch {}
}
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0; const waiting = {};
ws.onmessage = (m) => { const msg = JSON.parse(m.data); if (msg.id && waiting[msg.id]) { waiting[msg.id](msg); delete waiting[msg.id]; } };
const send = (method, params = {}) => new Promise((r) => { const n = ++id; waiting[n] = r; ws.send(JSON.stringify({ id: n, method, params })); });
const evalJs = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
  return r.result?.result?.value;
};
const shot = async (path, format = "png") => {
  const r = await send("Page.captureScreenshot", { format, quality: format === "jpeg" ? 92 : undefined });
  writeFileSync(path, Buffer.from(r.result.data, "base64"));
};
await send("Page.enable");

// ---- 2. 모의 CNC: MDI 누르기 전·후 ----
const CW = 1740, CH = 1030;
await send("Emulation.setDeviceMetricsOverride", { width: CW, height: CH, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: `${SERVER}/cnc?scenario=finish&cursor=none` });
await sleep(2000);
// 초보자가 안내대로 누르는 세 곳: MDI 버튼 → FEED OVERRIDE 다이얼(낮춤) → CYCLE START. 누를 때마다 화면을 캡처한다
const center = (sel) => evalJs(`(() => { const r = document.querySelector('${sel}').getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
const press = (sel) => evalJs(`(() => { const b = document.querySelector('${sel}'); b.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, pointerId: 1 })); b.dispatchEvent(new PointerEvent("pointerup", { bubbles: true, pointerId: 1 })); return 1; })()`);
const targets = [await center('[data-k="MDI"]'), await center("#kFeed svg"), await center('[data-k="CS"]')];
await shot(`${BUILD}/cnc-0.png`);
await press('[data-k="MDI"]'); await sleep(900); await shot(`${BUILD}/cnc-1.png`);
await press('#kFeed [data-i="11"]'); await sleep(900); await shot(`${BUILD}/cnc-2.png`);   // 오버라이드를 낮은 눈금으로
await press('[data-k="CS"]'); await sleep(900); await shot(`${BUILD}/cnc-3.png`);
const cw = 600, ch = Math.round(cw * 364 / 648);  // 오른쪽 칸 비율. 누를 곳이 가운데 조금 왼쪽에 오게 자른다
const crops = targets.map((p) => ({ x: Math.max(0, Math.min(CW - cw, Math.round(p.x - cw * 0.45))), y: Math.max(0, Math.min(CH - ch, Math.round(p.y - ch * 0.48))), w: cw, h: ch }));
writeFileSync(`${BUILD}/data.json`, JSON.stringify({ task: memory.task, words, steps, cnc: { size: { w: CW, h: CH }, targets, crops } }));

// ---- 3. 장면 캡처 ----
const TYPES = { ".html": "text/html", ".json": "application/json", ".mp4": "video/mp4", ".jpg": "image/jpeg", ".png": "image/png" };
const server = createServer((req, res) => {
  const path = decodeURIComponent(req.url.split("?")[0]);  // 주소의 ?part=… 는 떼고 파일을 찾는다
  try {
    const body = readFileSync(join(BUILD, path)), type = TYPES[extname(path)] || "application/octet-stream";
    const range = /bytes=(\d*)-(\d*)/.exec(req.headers.range || "");  // 영상의 시각을 옮기려면 구간 요청을 받아야 한다
    if (!range) { res.writeHead(200, { "Content-Type": type, "Accept-Ranges": "bytes" }); res.end(body); return; }
    const start = +range[1] || 0, end = range[2] ? +range[2] : body.length - 1;
    res.writeHead(206, { "Content-Type": type, "Accept-Ranges": "bytes", "Content-Range": `bytes ${start}-${end}/${body.length}`, "Content-Length": end - start + 1 });
    res.end(body.subarray(start, end + 1));
  }
  catch { res.writeHead(404); res.end(); }
}).listen(9876);
await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: "http://127.0.0.1:9876/hero.html" });
await sleep(1500);
await evalJs("setup().then(() => 1)");
const end = await evalJs("T.end");
mkdirSync(`${BUILD}/frames`, { recursive: true });
let n = 0;
for (let t = 0; t < end; t += 1 / FPS) {
  await evalJs(`render(${t.toFixed(3)}).then(() => 1)`);
  await shot(`${BUILD}/frames/${String(n++).padStart(4, "0")}.png`);  // PNG: 그대로인 곳이 프레임마다 같아야 GIF가 작다
}
console.log(`프레임 ${n}장 (${end}초, ${FPS}fps)`);

server.close(); ws.close(); chrome.kill(); process.exit(0);
