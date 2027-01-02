// Records the Daily Recap (#/recap/render) to a 1080x1920, 30 fps MP4 for YouTube Shorts.
// Runs where Playwright and ffmpeg are installed (the Claude nightly job's machine); the site
// itself has no npm dependencies.
//
//   node scripts/render_short.js <output.mp4>
//
// It serves docs/ locally, pauses every animation on the page, steps the shared timeline one
// frame at a time (window.recapSeek) and pipes the screenshots into ffmpeg.

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const path = require("path");

const FPS = 30;
const out = path.resolve(process.argv[2] || "bracket-lab-short.mp4");
const docs = path.resolve(__dirname, "..", "docs");
const port = 8790 + Math.floor(Math.random() * 100);

(async () => {
  const server = spawn("python3", ["-m", "http.server", String(port), "--bind", "127.0.0.1"], { cwd: docs, stdio: "ignore" });
  await new Promise((r) => setTimeout(r, 1200));
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1 });
    await page.goto(`http://127.0.0.1:${port}/#/recap/render`);
    await page.waitForFunction(() => window.recapReady === true, null, { timeout: 60000 });
    const seconds = await page.evaluate(() => window.recapDuration);
    const frames = Math.round(seconds * FPS);

    const ff = spawn("ffmpeg", [
      "-y", "-loglevel", "error",
      "-f", "image2pipe", "-framerate", String(FPS), "-i", "-",
      "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",  // silent track for compatibility
      "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium",
      "-c:a", "aac", "-movflags", "+faststart", out,
    ], { stdio: ["pipe", "inherit", "inherit"] });
    const done = new Promise((res, rej) => ff.on("close", (c) => (c === 0 ? res() : rej(new Error(`ffmpeg exited ${c}`)))));

    for (let i = 0; i < frames; i++) {
      await page.evaluate((t) => window.recapSeek(t), i / FPS);
      const jpg = await page.screenshot({ type: "jpeg", quality: 92 });
      if (!ff.stdin.write(jpg)) await new Promise((r) => ff.stdin.once("drain", r));
    }
    ff.stdin.end();
    await done;
    console.log(`Wrote ${out} (${frames} frames, ${seconds}s)`);
  } finally {
    await browser.close();
    server.kill();
  }
})().catch((e) => { console.error(e); process.exit(1); });
