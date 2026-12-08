// 촬영 대본 그림: 모의 CNC 위에 대사 자막, 지시 대상 상자(번호 + 이름표), 걸리는 시간을 얹는다.
// ?spec=<JSON> {pre(상황 첫마디), cap, sub, time, press:[먼저 누를 버튼], marks:[{k, label}]}. cap 안의 [ ]는 노랑 강조(지시어·전문 용어).
addEventListener("load", () => setTimeout(() => {
  const spec = JSON.parse(new URLSearchParams(location.search).get("spec"));
  const find = (k) => document.querySelector(k.startsWith("#") ? k : `[data-k="${k}"]`);  // "#kFeed" 처럼 id도 된다
  for (const k of spec.press || []) find(k).dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, pointerId: 1 }));
  setTimeout(() => draw(spec), (spec.press || []).length ? 2600 : 0);
}, 400));

function draw(spec) {
  const css = document.createElement("style");
  css.textContent = `
    .sb-cap { position: fixed; left: 0; right: 0; top: 0; z-index: 200; padding: 10px 22px 12px; background: #0c0f14f2; color: #fff; font-family: -apple-system, "Apple SD Gothic Neo", sans-serif; }
    .sb-cap h1 { margin: 0; font-size: 22px; font-weight: 700; } .sb-cap h1 mark { background: none; color: #ffd93d; }
    .sb-cap .pre { margin: 0 0 3px; font-size: 16px; color: #fff; opacity: .85; }
    .sb-cap p { margin: 4px 0 0; font-size: 14px; color: #c9ced8; }
    .sb-time { position: fixed; right: 18px; top: 12px; z-index: 201; background: #ffd400; color: #111; font: 800 18px -apple-system, sans-serif; padding: 6px 12px; border-radius: 8px; }
    .sb-box { position: absolute; z-index: 150; border: 4px solid #ff2d55; border-radius: 8px; box-shadow: 0 0 0 3px #ff2d5540; pointer-events: none; }
    .sb-n { position: absolute; left: -22px; top: -22px; width: 36px; height: 36px; border-radius: 50%; background: #ff2d55; color: #fff; border: 3px solid #fff;
            font: 800 19px Arial; display: grid; place-items: center; }
    .sb-l { position: absolute; left: -4px; top: calc(100% + 6px + var(--row, 0) * 34px); white-space: nowrap; background: #ff2d55; color: #fff; border: 2px solid #fff; border-radius: 6px;
            font: 800 15px -apple-system, "Apple SD Gothic Neo", sans-serif; padding: 3px 9px; }`;
  document.head.appendChild(css);
  const fit = document.querySelector("#fit"), r = fit.getBoundingClientRect(), k = r.width / 1720;
  spec.marks.forEach((m, i) => {
    const b = document.querySelector(m.k.startsWith("#") ? m.k : `[data-k="${m.k}"]`).getBoundingClientRect();
    const d = document.createElement("div"); d.className = "sb-box";
    Object.assign(d.style, { left: `${(b.left - r.left) / k - 8}px`, top: `${(b.top - r.top) / k - 8}px`, width: `${b.width / k + 8}px`, height: `${b.height / k + 8}px` });
    const n = m.n ?? i + 1;  // 단계 그림(①②③)에서는 그 단계 번호
    d.innerHTML = `<b class="sb-n">${n}</b><span class="sb-l"></span>`;
    d.style.setProperty("--row", i);  // 이웃한 버튼끼리 이름표가 겹치지 않게 줄을 바꾼다
    d.querySelector(".sb-l").textContent = `${n}. ${m.label}`;
    fit.appendChild(d);
  });
  const cap = document.createElement("div"); cap.className = "sb-cap";
  const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  cap.innerHTML = (spec.pre ? `<div class="pre"></div>` : "") + `<h1>${esc(spec.cap).replace(/\[(.+?)\]/g, "<mark>$1</mark>")}</h1><p></p>`;
  cap.querySelector("p").textContent = spec.sub;
  if (spec.pre) cap.querySelector(".pre").textContent = `상황 · "${spec.pre}"`;
  document.body.appendChild(cap);
  const t = document.createElement("div"); t.className = "sb-time"; t.textContent = `⏱ 약 ${spec.time}초`;
  document.body.appendChild(t);
}
