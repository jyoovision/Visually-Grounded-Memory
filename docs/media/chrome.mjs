// README 그림 스크립트가 띄우는 헤드리스 Chrome의 위치.
// CHROME 환경 변수 → macOS 앱 → PATH의 google-chrome · chromium (Linux)
import { execSync } from "node:child_process";
import { existsSync } from "node:fs";

export function chromePath() {
  if (process.env.CHROME) return process.env.CHROME;
  const mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
  if (existsSync(mac)) return mac;
  for (const name of ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]) {
    try { return execSync(`command -v ${name}`, { encoding: "utf8" }).trim(); } catch {}
  }
  throw new Error("Chrome을 찾지 못했습니다. CHROME=<Chrome 실행 파일 경로> 로 알려 주세요.");
}
