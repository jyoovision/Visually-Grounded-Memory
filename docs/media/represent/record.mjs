// Represent GIF의 프레임을 녹화한다 (make.sh가 부른다).
//   node record.mjs <빌드 폴더> <영상> <서버 주소>
// 개발자 화면(/dev?embed=1, 데모 화면의 REPRESENT 칸)을 연 채로 영상을 올리고, 기억이 다 만들어질 때까지 화면을 녹화한다.
// 프레임과 시각은 <빌드 폴더>/frames/ 에, 단계가 바뀐 시각은 marks.json 에 남는다 (make.sh가 기다리는 구간을 빨리 감는 데 쓴다).
import { spawn } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { basename } from "node:path";

const [BUILD, VIDEO, SERVER] = process.argv.slice(2);
const W = 880, H = 620;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
mkdirSync(`${BUILD}/frames`, { recursive: true });
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-port=9336", "--hide-scrollbars", `--user-data-dir=${BUILD}/profile`, "about:blank"], { stdio: "ignore" });
let target;
for (let i = 0; i < 40 && !target; i++) {
  await sleep(250);
  try { target = (await (await fetch("http://127.0.0.1:9336/json")).json()).find((t) => t.type === "page"); } catch {}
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

await send("Page.enable");
await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: `${SERVER}/dev?embed=1` });
await sleep(2500);
await send("Page.startScreencast", { format: "jpeg", quality: 85, maxWidth: W, maxHeight: H });
await sleep(1500);

// 영상 올리기 (안경이 "장면 기록하기"로 보내는 것과 같은 요청)
const form = new FormData();
form.append("video", new Blob([readFileSync(VIDEO)]), basename(VIDEO));
form.append("consent", "true");
const up = await (await fetch(`${SERVER}/api/clips`, { method: "POST", body: form })).json();
const clip = up.clip.id;
const marks = [Date.now() / 1000];  // 올린 때, 그리고 진행 단계(step)가 바뀔 때마다
let last = null, final = null;
for (let i = 0; i < 1200; i++) {
  await sleep(250);
  const state = await (await fetch(`${SERVER}/api/clips/${clip}`)).json();
  if (state.step !== last) { last = state.step; marks.push(Date.now() / 1000); }
  if (state.state === "done" || state.state === "failed") { final = state.state; marks.push(Date.now() / 1000); break; }
}
await sleep(4000);  // 마지막 단계가 그려지고 내려가는 것까지
await send("Page.stopScreencast");
await sleep(300);
const times = frames.map((f, i) => { writeFileSync(`${BUILD}/frames/${String(i).padStart(5, "0")}.jpg`, Buffer.from(f.data, "base64")); return f.t; });
writeFileSync(`${BUILD}/frames/times.json`, JSON.stringify(times));
writeFileSync(`${BUILD}/frames/marks.json`, JSON.stringify(marks));
console.log(`${clip} ${final} · 단계 바뀜 ${marks.length}번 · 프레임 ${frames.length}장 · ${(times[times.length - 1] - times[0]).toFixed(1)}초`);
ws.close(); chrome.kill(); process.exit(0);
