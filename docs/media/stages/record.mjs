// README "동작 방식" 그림 중 화면에서 찍는 것 (make.sh가 부른다). 서버(:8000)가 켜져 있어야 한다.
//   node record.mjs glasses  <출력.png>        배너용 3D 안경 렌더 (docs/media/banner/glasses3d.html, three.js)
//   node record.mjs banner   <출력.png>        README 맨 위 배너 (docs/media/banner/banner.html, 배경 투명)
//   node record.mjs verify   <출력.png>        실험 화면(/study) 첫 장면 (참가자 표, 결과 칸은 숨김)
//   node record.mjs transfer <프레임 폴더>     데모 화면(/)에서 안경 시뮬레이터에 MDI를 묻고, 안내대로 모의 CNC를 누르는 장면
// 화면은 1600×900으로 그리고 make.sh가 960×540으로 줄인다.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [WHAT, OUT] = process.argv.slice(2);
const SERVER = "http://127.0.0.1:8000";
const W = 1600, H = 900;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const profile = mkdtempSync(join(tmpdir(), "vgm-stage-"));
const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-port=9337", "--hide-scrollbars", `--user-data-dir=${profile}`, "about:blank"], { stdio: "ignore" });
let target;
for (let i = 0; i < 40 && !target; i++) {
  await sleep(250);
  try { target = (await (await fetch("http://127.0.0.1:9337/json")).json()).find((t) => t.type === "page"); } catch {}
}
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0; const waiting = {}; const frames = [];
ws.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg.id && waiting[msg.id]) { waiting[msg.id](msg); delete waiting[msg.id]; }
  if (msg.method === "Page.screencastFrame") {
    frames.push({ t: msg.params.metadata.timestamp, data: msg.params.data });
    ws.send(JSON.stringify({ id: ++id, method: "Page.screencastFrameAck", params: { sessionId: msg.params.sessionId } }));
  }
};
const send = (method, params = {}) => new Promise((r) => { const n = ++id; waiting[n] = r; ws.send(JSON.stringify({ id: n, method, params })); });
const evalJs = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
  return r.result?.result?.value;
};
const done = () => { ws.close(); chrome.kill(); setTimeout(() => { rmSync(profile, { recursive: true, force: true }); process.exit(0); }, 300); };
await send("Page.enable");
await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });

if (WHAT === "glasses") {  // node record.mjs glasses <출력.png> : 3D 안경 렌더 (docs/media/banner/glasses3d.html, three.js), 배경 투명
  await send("Emulation.setDeviceMetricsOverride", { width: 1100, height: 620, deviceScaleFactor: 1, mobile: false });
  await send("Emulation.setDefaultBackgroundColorOverride", { color: { r: 0, g: 0, b: 0, a: 0 } });
  await send("Page.navigate", { url: new URL("../banner/glasses3d.html", import.meta.url).href });
  for (let i = 0; i < 60 && !(await evalJs("!!window.ready")); i++) await sleep(250);
  await sleep(500);
  const shot = await send("Page.captureScreenshot", { format: "png" });
  writeFileSync(OUT, Buffer.from(shot.result.data, "base64"));
  done();
  await new Promise(() => {});
}
if (WHAT === "banner") {  // node record.mjs banner <출력.png> : docs/media/banner/banner.html 을 배경 투명으로
  await send("Emulation.setDeviceMetricsOverride", { width: 1600, height: 420, deviceScaleFactor: 1, mobile: false });
  await send("Emulation.setDefaultBackgroundColorOverride", { color: { r: 0, g: 0, b: 0, a: 0 } });
  await send("Page.navigate", { url: new URL("../banner/banner.html", import.meta.url).href });
  await sleep(1000);
  const shot = await send("Page.captureScreenshot", { format: "png" });
  writeFileSync(OUT, Buffer.from(shot.result.data, "base64"));
  done();
  await new Promise(() => {});
}
if (WHAT === "verify") {
  await send("Page.navigate", { url: `${SERVER}/study` });
  await sleep(2500);
  // 결과 칸은 아래에 잘려 보이므로 빼고, 참가자 표를 화면 가운데에
  await evalJs(`document.getElementById("results").style.display = "none"; document.getElementById("study").style.placeItems = "center"; 1`);
  const shot = await send("Page.captureScreenshot", { format: "png" });
  writeFileSync(OUT, Buffer.from(shot.result.data, "base64"));
  done();
  await new Promise(() => {});  // 끝날 때까지 아래(transfer)로 가지 않는다
}

// ---- transfer ----
mkdirSync(OUT, { recursive: true });
await send("Page.navigate", { url: `${SERVER}/?view=demo&glasses=sim&cnc=finish` });
await sleep(3500);
// 초보자의 손가락: 데모 화면 위에 얹고, 모의 CNC 칸 안의 버튼 위치로 옮긴다
await evalJs(`(() => {
  const s = document.createElement("style");
  s.textContent = "#finger{position:fixed;left:0;top:0;z-index:99;font-size:56px;line-height:1;opacity:0;filter:drop-shadow(0 6px 10px rgba(0,0,0,.5));transition:transform 1.1s cubic-bezier(.65,0,.35,1),opacity .4s;pointer-events:none}" +
    "#rip{position:fixed;z-index:98;width:18px;height:18px;margin:-9px 0 0 -9px;border-radius:50%;border:3px solid #44ff96;opacity:0;pointer-events:none}" +
    "#rip.on{animation:rip .7s ease-out forwards}@keyframes rip{from{opacity:1;transform:scale(.6)}to{opacity:0;transform:scale(4.5)}}";
  document.head.append(s);
  const f = document.createElement("div"); f.id = "finger"; f.textContent = "👆"; document.body.append(f);
  const r = document.createElement("div"); r.id = "rip"; document.body.append(r);
  f.style.transform = "translate(1500px, 950px)";
  return 1;
})()`);
const where = (sel) => evalJs(`(() => {  // CNC 칸(iframe) 안의 요소가 이 화면에서 있는 곳
  const fr = document.getElementById("cncFrame"), a = fr.getBoundingClientRect();
  const b = fr.contentDocument.querySelector('${sel}').getBoundingClientRect();
  return { x: a.left + b.left + b.width / 2, y: a.top + b.top + b.height / 2 };
})()`);
const moveFinger = (p) => evalJs(`(() => { const f = document.getElementById("finger"); f.style.opacity = 1; f.style.transform = "translate(${p.x - 22}px, ${p.y - 2}px)"; return 1; })()`);
const tapAt = async (p, sel) => {
  await evalJs(`(() => {
    const f = document.getElementById("finger"), r = document.getElementById("rip");
    f.animate([{ transform: f.style.transform }, { transform: f.style.transform + " translateY(6px) scale(.9)" }, { transform: f.style.transform }], { duration: 360 });
    r.style.left = "${p.x}px"; r.style.top = "${p.y}px"; r.classList.remove("on"); void r.offsetWidth; r.classList.add("on");
    const b = document.getElementById("cncFrame").contentDocument.querySelector('${sel}');
    b.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, pointerId: 1 }));
    b.dispatchEvent(new PointerEvent("pointerup", { bubbles: true, pointerId: 1 }));
    return 1;
  })()`);
};
const KEYS = { Enter: [13, "\r"], ArrowRight: [39, ""] };
const key = async (k) => {
  const [code, text] = KEYS[k];
  await send("Input.dispatchKeyEvent", { type: "keyDown", key: k, windowsVirtualKeyCode: code, text });
  await send("Input.dispatchKeyEvent", { type: "keyUp", key: k, windowsVirtualKeyCode: code });
};
const sim = (e) => evalJs("document.getElementById('simFrame').contentWindow.eval(" + JSON.stringify(e) + ")");

// 시작 전에 바이스를 물려 둔다 (풀린 채로 CYCLE START를 누르면 알람이 뜬다)
await evalJs(`(() => { const b = document.getElementById("cncFrame").contentDocument.querySelector('[data-k="WCL"]'); b.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, pointerId: 1 })); b.dispatchEvent(new PointerEvent("pointerup", { bubbles: true, pointerId: 1 })); return 1; })()`);
await sleep(800);
await send("Page.startScreencast", { format: "png", maxWidth: W, maxHeight: H });
await sleep(1000);
await key("Enter"); await sleep(1200);                                         // 메뉴: 데모
await sim(`document.getElementById('question').value = 'MDI로 바꾸고 오버라이드 낮추는 거 어떻게 해?'; 1`); await sleep(1200);
await sim(`document.getElementById('askForm').requestSubmit(); 1`);
for (let i = 0; i < 80 && (await sim("screen.t")) === "thinking"; i++) await sleep(250);
await sleep(2200);                                                             // 단계 목록
const steps = [['[data-k="MDI"]', '[data-k="MDI"]'], ["#kFeed svg", '#kFeed [data-i="11"]'], ['[data-k="CS"]', '[data-k="CS"]']];
for (const [i, [at, press]] of steps.entries()) {
  await key(i === 0 ? "Enter" : "ArrowRight"); await sleep(1800);              // 안경: 그 단계 안내
  const p = await where(at);
  await moveFinger(p); await sleep(1300);
  await tapAt(p, press); await sleep(1400);
}
await sleep(1200);
await send("Page.stopScreencast");
await sleep(300);
const times = frames.map((f, i) => { writeFileSync(`${OUT}/${String(i).padStart(5, "0")}.png`, Buffer.from(f.data, "base64")); return f.t; });
writeFileSync(`${OUT}/times.json`, JSON.stringify(times));
console.log("CNC 알람:", JSON.stringify(await evalJs("document.getElementById('cncFrame').contentWindow.cnc.scenario.alarms")));
console.log(`transfer: 프레임 ${frames.length}장 · ${(times[times.length - 1] - times[0]).toFixed(1)}초 · 마지막 화면 ${await sim("screen.t + ' ' + screen.index")}`);
done();
