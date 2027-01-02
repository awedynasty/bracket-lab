// Nasta's Bracket Lab - Daily Recap (YouTube Short).
// Builds a 1080x1920 animated "stage" from data/recap.json. Every animation is a CSS animation
// with a delay on one shared timeline, so scripts/render_short.js can pause them and step
// through time frame by frame (window.recapSeek) to record a smooth MP4.

const Recap = (() => {
  const W = 1080, H = 1920;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pct = (x) => `${Math.round(x * 100)}%`;
  function logoUrl(t, px = 256) {
    if (!t || !t.logo) return "";
    if (!t.logo.includes("/i/teamlogos/")) return t.logo;
    const path = t.logo.replace(/^https?:\/\/a\.espncdn\.com/, "").replace("/500/", "/500-dark/");
    return `https://a.espncdn.com/combiner/i?img=${path}&h=${px}&w=${px}`;
  }

  // One element that animates in at `at` seconds (absolute timeline).
  const anim = (at, name = "rc-pop", dur = 0.5) => `style="animation: ${name} ${dur}s cubic-bezier(.2,.8,.2,1) ${at}s both"`;

  function scene(s, t0, T) {
    const t = (id) => T[id] || {};
    const L = (id, cls = "") => `<img class="rc-logo ${cls}" src="${esc(logoUrl(t(id)))}" alt="">`;
    const nm = (id) => esc(t(id).name || "");
    let body = "";
    if (s.kind === "title") {
      body = `<div class="rc-center">
        <div class="rc-kicker" ${anim(t0 + 0.1)}>Nasta's</div>
        <div class="rc-hero" ${anim(t0 + 0.25)}>Bracket Lab<br><span>Daily</span></div>
        <div class="rc-rule" style="animation: rc-sweep .8s ease ${t0 + 0.6}s both"></div>
        <div class="rc-sub" ${anim(t0 + 0.9)}>${esc(s.sub)}</div></div>`;
    } else if (s.kind === "results") {
      body = `<div class="rc-h" ${anim(t0 + 0.1)}>${esc(s.title)}</div>
        <div class="rc-list">${s.games.map((g, i) => `<div class="rc-game ${g.upset >= 25 ? "upset" : ""}" ${anim(t0 + 0.5 + i * 0.6, "rc-slide")}>
          ${g.upset >= 25 ? `<div class="rc-tag">Upset</div>` : ""}
          <div class="rc-side">${L(g.winner)}<div class="rc-nm">${nm(g.winner)}</div><div class="rc-rk">${esc(s.rankLabel)} ${g.winnerRank}</div></div>
          <div class="rc-mid"><div class="rc-score">${esc(g.score)}</div><div class="rc-def">def.</div></div>
          <div class="rc-side dim">${L(g.loser)}<div class="rc-nm">${nm(g.loser)}</div><div class="rc-rk">${esc(s.rankLabel)} ${g.loserRank}</div></div>
        </div>`).join("") || `<div class="rc-empty">Quiet night on the court.</div>`}</div>`;
    } else if (s.kind === "movers") {
      const row = (r, i, up) => `<div class="rc-move ${up ? "up" : "down"}" ${anim(t0 + 0.5 + i * 0.35, "rc-slide")}>
        ${L(r.id, "sm")}<div class="rc-mname">${nm(r.id)}</div>
        <div class="rc-bar"><i style="width:${Math.max(3, r.to * 100)}%; animation: rc-grow .9s ease ${t0 + 0.8 + i * 0.35}s both"></i></div>
        <div class="rc-mval">${pct(r.from)} → <b>${pct(r.to)}</b></div></div>`;
      body = `<div class="rc-h" ${anim(t0 + 0.1)}>${esc(s.title)}</div>
        ${s.up.length ? `<div class="rc-colhead up" ${anim(t0 + 0.3)}>▲ Rising</div>${s.up.map((r, i) => row(r, i, true)).join("")}` : ""}
        ${s.down.length ? `<div class="rc-colhead down" ${anim(t0 + 0.3 + s.up.length * 0.35)}>▼ Falling</div>${s.down.map((r, i) => row(r, i + s.up.length, false)).join("")}` : ""}`;
    } else if (s.kind === "ones" || s.kind === "future") {
      const isNew = (id) => s.kind === "future" && (s.newcomers || []).includes(id);
      body = `<div class="rc-h" ${anim(t0 + 0.1)}>${esc(s.title)}</div>
        <div class="rc-grid">${s.ids.map((id, i) => `<div class="rc-seed ${isNew(id) ? "new" : ""}" ${anim(t0 + 0.5 + i * 0.35, "rc-zoom", 0.6)}>
          ${isNew(id) ? `<div class="rc-tag">New</div>` : ""}${L(id, "lg")}<div class="rc-nm">${nm(id)}</div>
          <div class="rc-rk">${s.kind === "future" && t(id).proj ? `proj. ${t(id).proj.wins.toFixed(0)}-${t(id).proj.losses.toFixed(0)}` : `${t(id).wins}-${t(id).losses}`}</div></div>`).join("")}</div>`;
    } else if (s.kind === "bubble") {
      const col = (list, cls, head, d) => `<div class="rc-bcol ${cls}"><div class="rc-colhead ${cls}" ${anim(t0 + d)}>${head}</div>
        ${list.map((r, i) => `<div class="rc-brow" ${anim(t0 + d + 0.3 + i * 0.3, "rc-slide")}>${L(r.id, "sm")}<div class="rc-mname">${nm(r.id)}</div><div class="rc-chip">${pct(r.chance)}</div></div>`).join("")}</div>`;
      body = `<div class="rc-h" ${anim(t0 + 0.1)}>${esc(s.title)}</div>
        ${col(s.lastIn, "up", "Last In", 0.4)}${col(s.firstOut, "down", "First Out", 1.6)}`;
    } else if (s.kind === "outro") {
      body = `<div class="rc-center">
        <div class="rc-hero" ${anim(t0 + 0.1)}>Nasta's<br><span>Bracket Lab</span></div>
        <div class="rc-rule" style="animation: rc-sweep .8s ease ${t0 + 0.4}s both"></div>
        <div class="rc-sub" ${anim(t0 + 0.7)}>${esc(s.sub)}</div>
        <div class="rc-kicker" ${anim(t0 + 1.0)}>Full bracket · every team's odds</div></div>`;
    }
    return body;
  }

  function stageHtml(recap, T) {
    let t = 0;
    const parts = recap.scenes.map((s) => {
      const t0 = t, t1 = t + s.seconds;
      t = t1;
      // Scene visible from t0 to t1 (fade out over the last 0.3 s; the last scene holds).
      const last = t1 >= recap.seconds;
      return `<section class="rc-scene" style="animation: rc-show ${s.seconds}s linear ${t0}s both${last ? "" : `, rc-hide .3s ease ${t1 - 0.3}s forwards`}">
        ${scene(s, t0, T)}
        <div class="rc-caption" style="animation: rc-pop .4s ease ${t0 + 0.15}s both">${esc(s.line)}</div>
      </section>`;
    }).join("");
    return `<div class="rc-stage" style="width:${W}px;height:${H}px">
      <div class="rc-top"><span>Nasta's <b>Bracket Lab</b></span><span>${esc(recap.date)}</span></div>
      <div class="rc-progress"><i style="animation: rc-grow ${recap.seconds}s linear 0s both"></i></div>
      ${parts}
    </div>`;
  }

  // Wait for every logo so frames never show a half-loaded image.
  function imagesReady(root) {
    return Promise.all([...root.querySelectorAll("img")].map((img) => img.complete ? 0
      : new Promise((r) => { img.onload = img.onerror = r; })));
  }

  // Render mode: the page is just the stage at full size, paused, with a seek hook.
  async function renderMode(recap, T) {
    document.body.classList.add("rc-render");
    document.body.innerHTML = stageHtml(recap, T);
    await document.fonts.ready;
    await imagesReady(document.body);
    const anims = () => document.getAnimations();
    anims().forEach((a) => a.pause());
    window.recapSeek = (sec) => { anims().forEach((a) => { a.currentTime = sec * 1000; }); };
    window.recapSeek(0);
    window.recapDuration = recap.seconds;
    window.recapReady = true;
  }

  return { stageHtml, imagesReady, renderMode, W, H };
})();
