// Exercise bank UI: search + facets, exercise view, exam basket -> Word.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const GRADE_HE = { 7: "ז׳", 8: "ח׳", 9: "ט׳", 10: "י׳", 11: "י״א", 12: "י״ב" };
const DIFF_HE = { 1: "קל", 2: "בינוני", 3: "קשה" };
const MATCH_HE = { vector: "משמעות", trigram: "דמיון טקסט", fts: "מילים", topics: "נושא" };
const HUES = {
  ALG: "#4f46e5", WORD: "#0891b2", FUNC: "#7c3aed", GEO: "#059669", ANAGEO: "#0d9488", SPACE: "#2563eb",
  TRIG: "#db2777", CALC: "#dc2626", SEQ: "#ea580c", GROWTH: "#65a30d", LP: "#9333ea", PROB: "#d97706",
  STAT: "#0284c7", VEC: "#475569", CPLX: "#be123c",
};
const PAGE = 24;
const ICON = {
  x: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="m5 12 5 5 9-10"/></svg>',
  fig: '<svg viewBox="0 0 24 24" style="width:14px;height:14px"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="m3 16 5-5 4 4 3-3 6 6"/></svg>',
  sol: '<svg viewBox="0 0 24 24" style="width:14px;height:14px"><path d="M9 11l3 3 8-8"/><path d="M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9"/></svg>',
  warn: '<svg viewBox="0 0 24 24"><path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4M12 17h.01"/></svg>',
  grip: '<svg viewBox="0 0 24 24"><circle cx="9" cy="6" r="1"/><circle cx="15" cy="6" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="9" cy="18" r="1"/><circle cx="15" cy="18" r="1"/></svg>',
  doc: '<svg viewBox="0 0 24 24"><path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5"/></svg>',
  down: '<svg viewBox="0 0 24 24"><path d="M12 4v12M6 11l6 6 6-6M5 20h14"/></svg>',
};

// ---------------------------------------------------------------- storage (never required)
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
};

// ---------------------------------------------------------------- state
const MULTI = ["domain", "level", "difficulty", "topic", "keyword", "year", "source"];
const state = {
  q: "", status: "any", grade: "", has_diagram: false, has_solution: false,
  domain: new Set(), level: new Set(), difficulty: new Set(), topic: new Set(), keyword: new Set(), year: new Set(), source: new Set(),
  offset: 0,
};
let META = null;
let results = [];
let lastQueryWords = [];
let basket = store.get("mx.basket", []);
let header = store.get("mx.header", { title: "מבחן במתמטיקה", school: "", grade: "", date: "", duration: "90 דקות", instructions: "ענו על כל השאלות.\nיש לנמק את התשובות ולהציג דרך פתרון." });
let opts = store.get("mx.opts", { answer_key: true, version_b: false, one_per_page: false });

function readUrl() {
  const p = new URLSearchParams(location.search);
  state.q = p.get("q") || "";
  state.status = p.get("status") || "any";
  state.grade = p.get("grade") || "";
  state.has_diagram = p.get("has_diagram") === "1";
  state.has_solution = p.get("has_solution") === "1";
  for (const k of MULTI) state[k] = new Set(p.getAll(k));
}
function params() {
  const p = new URLSearchParams();
  if (state.q) p.set("q", state.q);
  if (state.status !== "any") p.set("status", state.status);
  if (state.grade) p.set("grade", state.grade);
  if (state.has_diagram) p.set("has_diagram", "1");
  if (state.has_solution) p.set("has_solution", "1");
  for (const k of MULTI) for (const v of state[k]) p.append(k, v);
  return p;
}
function writeUrl() {
  const s = params().toString();
  history.replaceState(null, "", s ? `?${s}` : location.pathname);
}

// ---------------------------------------------------------------- helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
async function api(path, init) {
  const r = await fetch(path, init);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `שגיאה ${r.status}`);
  return body;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove("show"), 2200);
}
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const gradeLabel = (g) => (g ? `כיתה ${GRADE_HE[g] || g}` : "");

// ---------------------------------------------------------------- exercise text -> HTML (+ KaTeX)
const MATH = /(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$|(?<!\\)\$([\s\S]+?)(?<!\\)\$/g;
const SUB = /^\s*(?:([א-ת])['׳]?\.|\((\d{1,2})\)|(\d{1,2})\.|\(([א-ת])\))\s/;
const TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function tex(latex, display) {
  if (!window.katex) return `<code class="tex-err">${esc(latex)}</code>`;
  try {
    return katex.renderToString(latex, { throwOnError: false, displayMode: display, strict: "ignore", output: "html" });
  } catch {
    return `<code class="tex-err">${esc(latex)}</code>`;
  }
}
function highlight(html, words) {
  if (!words.length) return html;
  const re = new RegExp(`(${words.map((w) => reEsc(esc(w))).join("|")})`, "g");
  return html.replace(re, "<mark>$1</mark>");
}
function inline(s, words = []) {
  let out = "", pos = 0;
  for (const m of s.matchAll(MATH)) {
    out += highlight(esc(s.slice(pos, m.index).replace(/\\\$/g, "$")), words);
    out += tex(m[1] ?? m[2], m[1] !== undefined);
    pos = m.index + m[0].length;
  }
  return out + highlight(esc(s.slice(pos).replace(/\\\$/g, "$")), words);
}
const splitRow = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
function renderEx(text, words = []) {
  const lines = String(text || "").replace(/\r\n/g, "\n").split("\n");
  let html = "";
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim()) continue;
    if (line.includes("|") && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1])) {
      const rows = [splitRow(line)];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(splitRow(lines[i++]));
      i--;
      html += `<div class="table-wrap"><table class="ex-table">${rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c, words)}</td>`).join("")}</tr>`).join("")}</table></div>`;
      continue;
    }
    const t = line.trim();
    const m = SUB.exec(t);
    if (m) {
      const marker = m[0].trim();
      html += `<p class="${m[2] || m[4] ? "sub2" : "sub"}"><span class="marker">${esc(marker)}</span> ${inline(t.slice(marker.length).trim(), words)}</p>`;
    } else {
      html += `<p>${inline(t, words)}</p>`;
    }
  }
  return html;
}

// ---------------------------------------------------------------- facets
function chip(label, pressed, attrs, n, hue) {
  return `<button class="chip" aria-pressed="${pressed}" ${attrs}${hue ? ` style="--hue:${hue}"` : ""}>${hue ? '<span class="dot"></span>' : ""}${esc(label)}${n != null ? ` <span class="n">${n}</span>` : ""}</button>`;
}
function renderFacets() {
  const m = META;
  const statusCount = Object.fromEntries(m.statuses.map((s) => [s.code, s.count]));
  const seg = [["any", "הכול", m.total], ["approved", "מאושרים", statusCount.approved || 0], ["pending_review", "ממתינים", statusCount.pending_review || 0]];
  const domains = [...m.domains].sort((a, b) => b.count - a.count);
  $("#facetBody").innerHTML = `
    <div class="facet"><h3>סטטוס</h3>
      <div class="seg">${seg.map(([c, l, n]) => `<button data-status="${c}" aria-pressed="${state.status === c}">${l} <span class="n" style="color:var(--muted);font-size:12px">${n}</span></button>`).join("")}</div>
    </div>
    <div class="facet"><h3>תחום</h3><div class="chips">
      ${domains.map((d) => chip(d.label, state.domain.has(d.code), `data-multi="domain" data-v="${d.code}"`, d.count, HUES[d.code])).join("")}
    </div></div>
    <div class="facet"><h3>כיתה</h3><div class="chips">
      ${m.grades.map((g) => chip(GRADE_HE[g.code] || g.code, state.grade === String(g.code), `data-grade="${g.code}"`, g.count)).join("")}
    </div></div>
    <div class="facet"><h3>רמה</h3><div class="chips">
      ${m.levels.map((l) => chip(l.label, state.level.has(l.code), `data-multi="level" data-v="${l.code}"`, l.count)).join("")}
    </div></div>
    <div class="facet"><h3>רמת קושי</h3><div class="chips">
      ${m.difficulties.map((d) => chip(DIFF_HE[d.code], state.difficulty.has(String(d.code)), `data-multi="difficulty" data-v="${d.code}"`, d.count)).join("")}
    </div></div>
    <div class="facet"><h3>מאפיינים</h3>
      <label class="toggle">עם שרטוט / גרף <span class="switch"><input type="checkbox" data-bool="has_diagram" ${state.has_diagram ? "checked" : ""}><span></span></span></label>
      <label class="toggle">עם פתרון במאגר <span class="switch"><input type="checkbox" data-bool="has_solution" ${state.has_solution ? "checked" : ""}><span></span></span></label>
    </div>
    <div class="facet"><h3>נושאים</h3><div class="chips">
      ${m.topics.map((t) => chip(t.topic, state.topic.has(t.topic), `data-multi="topic" data-v="${esc(t.topic)}"`, t.n)).join("")}
    </div><div class="facet-note">בחירת כמה נושאים מציגה תרגילים שמכילים לפחות אחד מהם.</div></div>
    ${(m.years || []).length ? `<div class="facet"><h3>שנת הבחינה</h3><div class="chips">
      ${m.years.map((y) => chip(String(y.code), state.year.has(String(y.code)), `data-multi="year" data-v="${y.code}"`, y.count)).join("")}
    </div></div>` : ""}
    ${(m.keywords || []).length ? `<div class="facet"><h3>מילות מפתח</h3><div class="chips">
      ${m.keywords.map((k) => chip(k.keyword, state.keyword.has(k.keyword), `data-multi="keyword" data-v="${esc(k.keyword)}"`, k.n)).join("")}
    </div><div class="facet-note">שמות התיקיות בספרייה ומועד הבחינה.</div></div>` : ""}
    <div class="facet"><h3>קובץ מקור</h3><div class="sources">
      ${m.sources.map((s) => `<label class="source-opt"><input type="checkbox" data-multi="source" data-v="${s.id}" ${state.source.has(String(s.id)) ? "checked" : ""}><span>${esc(s.file_name)}</span><span class="n">${s.n}</span></label>`).join("")}
    </div></div>`;
}
function onFacetClick(e) {
  const b = e.target.closest("button, input");
  if (!b) return;
  if (b.dataset.status) state.status = b.dataset.status;
  else if (b.dataset.grade) state.grade = state.grade === b.dataset.grade ? "" : b.dataset.grade;
  else if (b.dataset.multi) {
    const set = state[b.dataset.multi], v = b.dataset.v;
    set.has(v) ? set.delete(v) : set.add(v);
  } else if (b.dataset.bool) state[b.dataset.bool] = b.checked;
  else return;
  renderFacets();
  search(true);
}

function activeChips() {
  const out = [];
  const add = (label, clear) => out.push({ label, clear });
  if (state.status !== "any") add(META.status_labels[state.status] || state.status, () => (state.status = "any"));
  if (state.grade) add(gradeLabel(state.grade), () => (state.grade = ""));
  const label = {
    domain: (v) => META.domains.find((d) => d.code === v)?.label || v,
    level: (v) => META.level_labels[v] || v,
    difficulty: (v) => DIFF_HE[v],
    topic: (v) => v,
    keyword: (v) => v,
    year: (v) => `שנת ${v}`,
    source: (v) => META.sources.find((s) => String(s.id) === v)?.file_name || v,
  };
  for (const k of MULTI) for (const v of state[k]) add(label[k](v), () => state[k].delete(v));
  if (state.has_diagram) add("עם שרטוט", () => (state.has_diagram = false));
  if (state.has_solution) add("עם פתרון", () => (state.has_solution = false));
  $("#activeChips").innerHTML = out.map((c, i) => `<button class="active-chip" data-i="${i}">${esc(c.label)} ${ICON.x}</button>`).join("");
  $$("#activeChips .active-chip").forEach((b) => b.addEventListener("click", () => { out[+b.dataset.i].clear(); renderFacets(); search(true); }));
}

// ---------------------------------------------------------------- search
let ctrl = null;
async function search(reset = true) {
  if (reset) state.offset = 0;
  writeUrl();
  activeChips();
  const p = params();
  p.set("limit", PAGE);
  p.set("offset", state.offset);
  if (ctrl) ctrl.abort();
  ctrl = new AbortController();
  if (reset) $("#grid").innerHTML = Array.from({ length: 6 }, () => '<div class="skeleton"></div>').join("");
  try {
    const r = await fetch(`/api/search?${p}`, { signal: ctrl.signal });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error);
    lastQueryWords = state.q ? data.query_words || [] : [];
    results = reset ? data.results : results.concat(data.results);
    renderResults(data, reset);
  } catch (err) {
    if (err.name === "AbortError") return;
    $("#grid").innerHTML = `<div class="empty"><div class="empty-ill">!</div><div class="big">משהו השתבש</div>${esc(err.message)}</div>`;
  }
}
function renderResults(data, reset) {
  const sorted = state.q ? "ממוין לפי התאמה" : "לפי סדר המקור";
  $("#summary").innerHTML = data.matched
    ? `נמצאו <b>${data.matched}</b> תרגילים <span style="color:var(--muted)">· ${sorted}</span>`
    : "לא נמצאו תרגילים";
  const warn = (data.warnings || []).filter((w) => !w.startsWith("no approved") || state.status === "approved");
  $("#warnings").innerHTML = warn.map((w) => `<div class="notice">${ICON.warn}<span>${esc(translateWarning(w))}</span></div>`).join("");
  const html = data.results.map(card).join("");
  if (reset) $("#grid").innerHTML = html || emptyState();
  else $("#grid").insertAdjacentHTML("beforeend", html);
  const more = $("#moreBtn");
  more.hidden = results.length >= data.matched;
  state.offset = results.length;
}
function translateWarning(w) {
  if (w.startsWith("no result contains")) return "אף תרגיל לא מכיל את מילות החיפוש או נושא תואם – התוצאות דומות רק בערך. ייתכן שהנושא עדיין לא קיים במאגר.";
  if (w.startsWith("no approved")) return "אין תרגילים מאושרים שמתאימים לסינון. אפשר לחפש גם בתרגילים שממתינים לבדיקה.";
  if (w.startsWith("vector ranking skipped")) return "חיפוש לפי משמעות אינו זמין כרגע (Ollama) – מוצגות התאמות טקסט בלבד.";
  if (w.startsWith("nothing matched")) return "שום דבר לא תאם את מילות החיפוש – מוצגים כל התרגילים שעברו את הסינון.";
  return w;
}
function emptyState() {
  return `<div class="empty"><div class="empty-ill">∅</div><div class="big">אין תוצאות</div>נסו מילים אחרות או הסירו חלק מהסינונים.</div>`;
}
const inBasket = (id) => basket.some((b) => b.id === id);
function tags(x, { withId = false } = {}) {
  const hue = HUES[x.domain] || "#64748b";
  return `${x.domain_he ? `<span class="tag domain" style="--hue:${hue}">${esc(x.domain_he)}</span>` : ""}
    ${x.grade ? `<span class="tag">${gradeLabel(x.grade)}</span>` : ""}
    ${x.level ? `<span class="tag">${esc(META.level_labels[x.level] || x.level)}</span>` : ""}
    ${x.difficulty ? `<span class="tag" title="רמת קושי">${DIFF_HE[x.difficulty]}<span class="diff" data-d="${x.difficulty}"><i></i><i></i><i></i></span></span>` : ""}
    ${(x.diagrams ?? x.diagram_count) ? `<span class="tag" title="שרטוטים">${ICON.fig}${x.diagrams ?? x.diagram_count}</span>` : ""}
    ${x.has_solution || x.solution_text || x.solution_short ? `<span class="tag" title="יש פתרון">${ICON.sol}פתרון</span>` : ""}
    ${x.status && x.status !== "approved" ? `<span class="tag status-${x.status}">${esc(META.status_labels[x.status] || x.status)}</span>` : x.status === "approved" ? `<span class="tag status-approved">מאושר</span>` : ""}
    ${x.needs_review ? `<span class="tag flag">מסומן לבדיקה</span>` : ""}
    ${withId ? `<span class="spacer"></span><span class="card-id">#${x.id}</span>` : ""}`;
}
function card(x) {
  const sim = x.similarity != null ? Math.max(0, Math.min(1, (x.similarity - 0.25) / 0.5)) : null;
  const matched = Object.keys(x.matched_by || {}).map((k) => MATCH_HE[k]).filter(Boolean);
  return `<article class="card ${inBasket(x.id) ? "in-basket" : ""}" data-id="${x.id}">
    <div class="card-top">${tags(x, { withId: true })}</div>
    ${state.q && matched.length ? `<div class="match">${sim != null ? `<span class="bar"><i style="width:${Math.round(sim * 100)}%"></i></span>` : ""}התאמה: ${matched.join(" · ")}</div>` : ""}
    <div class="card-body ex-text" data-open="${x.id}">${renderEx(x.text || x.snippet, lastQueryWords)}</div>
    ${x.topics?.length ? `<div class="card-topics">${x.topics.slice(0, 5).map((t) => `<button class="topic" data-topic="${esc(t)}">${esc(t)}</button>`).join("")}</div>` : ""}
    <div class="card-foot">
      <div class="card-src" title="${esc(x.source)}">${esc(x.source)}${x.source_question_no ? ` · שאלה ${esc(x.source_question_no)}` : ""}</div>
      <span class="spacer"></span>
      <button class="btn subtle" data-open="${x.id}">הצגה</button>
      ${basketBtn(x.id)}
    </div>
  </article>`;
}
const basketBtn = (id) => inBasket(id)
  ? `<button class="btn added" data-toggle="${id}">${ICON.check}במבחן</button>`
  : `<button class="btn" data-toggle="${id}">${ICON.plus}למבחן</button>`;

function onGridClick(e) {
  const t = e.target.closest("[data-toggle],[data-open],[data-topic]");
  if (!t) return;
  if (t.dataset.toggle) toggleBasket(+t.dataset.toggle);
  else if (t.dataset.topic) { state.topic.add(t.dataset.topic); renderFacets(); search(true); window.scrollTo({ top: 0, behavior: "smooth" }); }
  else if (t.dataset.open) openExercise(+t.dataset.open);
}

// ---------------------------------------------------------------- exercise dialog
async function openExercise(id) {
  const dlg = $("#exDialog");
  history.replaceState(null, "", `${location.pathname}${location.search}#ex=${id}`);
  $("#exBody").innerHTML = `<div class="dlg-body"><div class="skeleton" style="height:300px"></div></div>`;
  if (!dlg.open) dlg.showModal();
  try {
    const x = await api(`/api/exercise/${id}`);
    const meta = [
      ["מזהה", `#${x.id}`],
      ["מקור", [x.source_ref, x.file_name].filter(Boolean).join(" · ")],
      ["שאלה במקור", x.source_question_no],
      ["עמוד", x.source_page],
      ["שאלון", x.bagrut_code],
      ["נקודות במקור", x.total_points],
      ["נושאים", (x.topics || []).join(", ")],
      ["מועד הבחינה", [x.exam_season, x.exam_year].filter(Boolean).join(" ")],
      ["מילות מפתח", (x.keywords || []).join(", ")],
      ["סטטוס", x.status_he],
      ["שיטת חילוץ", x.extraction_method],
    ].filter(([, v]) => v !== null && v !== undefined && v !== "");
    $("#exBody").innerHTML = `
      <div class="dlg-head">
        <div style="flex:1;min-width:0">
          <h2>תרגיל #${x.id}${x.source_question_no ? ` <span style="color:var(--muted);font-weight:500">· שאלה ${esc(x.source_question_no)} במקור</span>` : ""}</h2>
          <div class="tags">${tags(x)}</div>
        </div>
        <button class="icon-btn" data-close aria-label="סגירה">${ICON.x}</button>
      </div>
      <div class="dlg-body">
        <div class="ex-text">${renderEx(x.hebrew_latex_text)}</div>
        ${x.diagrams.length ? `<div class="figs">${x.diagrams.map((d) => `<a href="${d.url}" target="_blank" rel="noopener"><img src="${d.url}" alt="שרטוט ${d.ordinal}" loading="lazy"></a>`).join("")}</div>` : ""}
        ${x.solution_short ? `<details class="solution" open><summary>תשובה סופית</summary><div class="ex-text">${renderEx(x.solution_short)}</div></details>` : ""}
        ${x.solution_text ? `<details class="solution"><summary>פתרון מלא</summary><div class="ex-text">${renderEx(x.solution_text)}</div></details>` : ""}
        ${x.near_duplicate ? `<div class="note">כמעט זהה לתרגיל <a href="#" data-open="${x.near_duplicate.id}">#${x.near_duplicate.id}</a> (${esc(x.near_duplicate.file_name)})</div>` : ""}
        ${x.review_note ? `<div class="note">${esc(x.review_note)}</div>` : ""}
        <div class="section-title">פרטים</div>
        <dl class="meta-grid">${meta.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
      </div>
      <div class="dlg-foot">
        <span id="dlgBasket">${basketBtn(x.id)}</span>
        <span class="spacer"></span>
        <button class="btn ghost" data-close>סגירה</button>
      </div>`;
    const item = results.find((r) => r.id === x.id);
    if (item) Object.assign(item, { text: x.hebrew_latex_text });
    openExercise.current = x;
  } catch (err) {
    $("#exBody").innerHTML = `<div class="dlg-body"><div class="notice">${ICON.warn}${esc(err.message)}</div><button class="btn ghost" data-close>סגירה</button></div>`;
  }
}
function onDialogClick(e) {
  const dlg = $("#exDialog");
  if (e.target === dlg) return dlg.close();
  const t = e.target.closest("[data-close],[data-toggle],[data-open]");
  if (!t) return;
  e.preventDefault();
  if (t.dataset.close !== undefined) dlg.close();
  else if (t.dataset.toggle) {
    const x = openExercise.current;
    toggleBasket(+t.dataset.toggle, x && { id: x.id, snippet: x.hebrew_latex_text, domain_he: x.domain_he, status: x.status, source: [x.source_ref, x.file_name].filter(Boolean).join(" · "), grade: x.grade });
    $("#dlgBasket").innerHTML = basketBtn(+t.dataset.toggle);
  } else if (t.dataset.open) openExercise(+t.dataset.open);
}

// ---------------------------------------------------------------- basket
function saveBasket() {
  store.set("mx.basket", basket);
  const c = $("#basketCount");
  c.textContent = basket.length;
  c.classList.remove("bump");
  void c.offsetWidth;
  c.classList.add("bump");
}
function toggleBasket(id, info) {
  const i = basket.findIndex((b) => b.id === id);
  if (i >= 0) {
    basket.splice(i, 1);
    toast("הוסר מהמבחן");
  } else {
    const x = info || results.find((r) => r.id === id);
    if (!x) return;
    basket.push({ id, points: null, snippet: x.text || x.snippet || "", domain_he: x.domain_he, status: x.status, source: x.source, grade: x.grade });
    toast(`נוסף למבחן · ${basket.length} שאלות`);
  }
  saveBasket();
  $$(`.card[data-id="${id}"]`).forEach((c) => {
    c.classList.toggle("in-basket", inBasket(id));
    const b = c.querySelector("[data-toggle]");
    if (b) b.outerHTML = basketBtn(id);
  });
  if ($("#sheet").classList.contains("open")) renderBasket();
}
function openSheet(open) {
  $("#sheet").classList.toggle("open", open);
  $("#sheet").setAttribute("aria-hidden", String(!open));
  $("#scrim").hidden = !open;
  if (open) renderBasket();
}
const firstLine = (t) => (t || "").split("\n").find((l) => l.trim() && !l.trim().startsWith("|")) || "";
function renderBasket(result) {
  const body = $("#sheetBody");
  if (!basket.length) {
    body.innerHTML = `<div class="basket-empty"><div class="empty-ill" style="margin-bottom:14px">${ICON.doc}</div><b>המבחן ריק</b><br>הוסיפו תרגילים מתוצאות החיפוש בעזרת הכפתור "למבחן".</div>`;
    return;
  }
  const total = basket.reduce((s, b) => s + (Number(b.points) || 0), 0);
  const unapproved = basket.filter((b) => b.status !== "approved").length;
  body.innerHTML = `
    <ol class="b-list" id="bList">
      ${basket.map((b, i) => `<li class="b-item" draggable="true" data-i="${i}">
        <span class="handle" title="גררו לשינוי הסדר">${ICON.grip}</span>
        <span class="b-num">${i + 1}</span>
        <div class="b-text"><div class="t">${inline(firstLine(b.snippet).slice(0, 160))}</div><small>#${b.id}${b.domain_he ? ` · ${esc(b.domain_he)}` : ""}</small></div>
        <input class="pts" type="number" min="0" max="100" inputmode="numeric" placeholder="נק׳" value="${b.points ?? ""}" data-pts="${i}" aria-label="נקודות לשאלה ${i + 1}">
        <button class="icon-btn rm" data-rm="${b.id}" aria-label="הסרה">${ICON.x}</button>
      </li>`).join("")}
    </ol>
    <div class="total-row ${total === 100 ? "ok" : ""}">
      <span>סה״כ <b>${total}</b> / 100 נק׳</span>
      <span class="total-bar"><i style="width:${Math.min(100, total)}%"></i></span>
      <button class="link-btn" id="evenPts">חלוקה שווה</button>
    </div>
    <div class="section-title" style="margin-top:4px">כותרת המבחן</div>
    <div class="form-grid">
      <label class="field full">כותרת<input data-h="title" value="${esc(header.title)}"></label>
      <label class="field">בית ספר<input data-h="school" value="${esc(header.school)}"></label>
      <label class="field">כיתה<input data-h="grade" value="${esc(header.grade)}" placeholder="למשל: י״א 3"></label>
      <label class="field">תאריך<input data-h="date" value="${esc(header.date)}" placeholder="למשל: 15.12.2026"></label>
      <label class="field">משך הבחינה<input data-h="duration" value="${esc(header.duration)}"></label>
      <label class="field full">הוראות (שורה לכל הוראה)<textarea data-h="instructions">${esc(header.instructions)}</textarea></label>
    </div>
    <div class="section-title">אפשרויות</div>
    <div class="opts">
      <label class="toggle">קובץ פתרונות נפרד <span class="switch"><input type="checkbox" data-o="answer_key" ${opts.answer_key ? "checked" : ""}><span></span></span></label>
      <label class="toggle">גרסה ב׳ (סדר שאלות מעורבב) <span class="switch"><input type="checkbox" data-o="version_b" ${opts.version_b ? "checked" : ""}><span></span></span></label>
      <label class="toggle">כל שאלה בעמוד נפרד <span class="switch"><input type="checkbox" data-o="one_per_page" ${opts.one_per_page ? "checked" : ""}><span></span></span></label>
    </div>
    ${unapproved ? `<div class="notice">${ICON.warn}<span>${unapproved} מהתרגילים עדיין לא אושרו בבדיקה – הקובץ ייווצר כטיוטה.</span></div>` : ""}
    <button class="btn lg" id="compileBtn" style="width:100%">${ICON.doc} יצירת קובץ Word</button>
    <div id="compileResult">${result || ""}</div>`;
  wireBasket();
}
function wireBasket() {
  const list = $("#bList");
  let from = null;
  list.addEventListener("dragstart", (e) => { const li = e.target.closest(".b-item"); from = +li.dataset.i; li.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
  list.addEventListener("dragend", (e) => e.target.closest(".b-item")?.classList.remove("dragging"));
  list.addEventListener("dragover", (e) => { e.preventDefault(); $$(".b-item", list).forEach((li) => li.classList.remove("over")); e.target.closest(".b-item")?.classList.add("over"); });
  list.addEventListener("drop", (e) => {
    e.preventDefault();
    const li = e.target.closest(".b-item");
    if (!li || from === null) return;
    const to = +li.dataset.i;
    const [m] = basket.splice(from, 1);
    basket.splice(to, 0, m);
    from = null;
    store.set("mx.basket", basket);
    renderBasket($("#compileResult")?.innerHTML);
  });
}
function onSheetInput(e) {
  const t = e.target;
  if (t.dataset.pts !== undefined) {
    basket[+t.dataset.pts].points = t.value === "" ? null : Math.max(0, Math.min(100, parseInt(t.value, 10) || 0));
    store.set("mx.basket", basket);
    const total = basket.reduce((s, b) => s + (Number(b.points) || 0), 0);
    const row = $(".total-row");
    row.classList.toggle("ok", total === 100);
    row.querySelector("b").textContent = total;
    row.querySelector(".total-bar i").style.width = `${Math.min(100, total)}%`;
  } else if (t.dataset.h) {
    header[t.dataset.h] = t.value;
    store.set("mx.header", header);
  } else if (t.dataset.o) {
    opts[t.dataset.o] = t.checked;
    store.set("mx.opts", opts);
  }
}
function onSheetClick(e) {
  const t = e.target.closest("[data-rm],#evenPts,#compileBtn");
  if (!t) return;
  if (t.dataset.rm) toggleBasket(+t.dataset.rm);
  else if (t.id === "evenPts") {
    const n = basket.length, base = Math.floor(100 / n), extra = 100 - base * n;
    basket.forEach((b, i) => (b.points = base + (i < extra ? 1 : 0)));
    store.set("mx.basket", basket);
    renderBasket($("#compileResult")?.innerHTML);
  } else if (t.id === "compileBtn") compile(t);
}
async function compile(btn) {
  const pts = Object.fromEntries(basket.filter((b) => b.points).map((b) => [b.id, b.points]));
  const total = Object.values(pts).reduce((a, b) => a + b, 0);
  if (Object.keys(pts).length && total !== 100 && !confirm(`סכום הנקודות הוא ${total} ולא 100. ליצור בכל זאת?`)) return;
  btn.disabled = true;
  btn.innerHTML = '<span class="spin"></span> יוצר קובץ…';
  const unapproved = basket.some((b) => b.status !== "approved");
  try {
    const r = await api("/api/compile", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        exercise_ids: basket.map((b) => b.id),
        header_info: { ...header, instructions: header.instructions, points_per_question: pts },
        options: { ...opts, preview: true, allow_unapproved: unapproved },
      }),
    });
    const KIND = { exam: "המבחן", answers: "פתרונות", version_b: "גרסה ב׳", version_b_answers: "פתרונות גרסה ב׳" };
    const html = `<div class="result-box">
      <h3>✓ הקבצים מוכנים</h3>
      <div class="files">${r.files.map((f) => `<a class="file-link" href="${f.url}" download>${ICON.down}${KIND[f.kind] || f.kind}<small>${esc(f.path.split("/").pop())}</small></a>`).join("")}</div>
      <div style="font-size:13px;color:var(--muted);margin-top:8px">${r.equations} נוסחאות${r.failed_equations ? ` · <b style="color:var(--danger)">${r.failed_equations} לא הומרו</b>` : " · כולן הומרו לנוסחאות Word"} · נשמר גם ב־<span dir="ltr">${esc(r.windows_path)}</span></div>
      ${(r.warnings || []).filter((w) => !w.startsWith("draft")).map((w) => `<div class="note">${esc(w)}</div>`).join("")}
      ${r.preview_urls ? `<div class="previews">${r.preview_urls.map((u) => `<a href="${u}" target="_blank"><img src="${u}?t=${Date.now()}" alt="תצוגה מקדימה"></a>`).join("")}</div>` : ""}
    </div>`;
    renderBasket(html);
    $("#compileResult").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    btn.disabled = false;
    btn.innerHTML = `${ICON.doc} יצירת קובץ Word`;
    $("#compileResult").innerHTML = `<div class="notice" style="margin-top:14px">${ICON.warn}<span>${esc(err.message)}</span></div>`;
  }
}

function openFromHash() {
  const m = /^#ex=(\d+)$/.exec(location.hash);
  if (m) openExercise(+m[1]);
  if (location.hash === "#basket") openSheet(true);
}

// ---------------------------------------------------------------- boot
async function boot() {
  readUrl();
  $("#q").value = state.q;
  $("#basketCount").textContent = basket.length;
  try {
    META = await api("/api/meta");
  } catch (err) {
    $("#grid").innerHTML = `<div class="empty"><div class="empty-ill">!</div><div class="big">השרת אינו זמין</div>${esc(err.message)}</div>`;
    return;
  }
  $("#brandCount").textContent = `${META.total} תרגילים במאגר`;
  renderFacets();
  search(true);
  openFromHash();
  window.addEventListener("hashchange", openFromHash);
  $("#exDialog").addEventListener("close", () => { if (location.hash.startsWith("#ex=")) history.replaceState(null, "", location.pathname + location.search); });

  const onType = debounce(() => { state.q = $("#q").value.trim(); search(true); }, 320);
  $("#q").addEventListener("input", onType);
  $("#searchForm").addEventListener("submit", (e) => { e.preventDefault(); state.q = $("#q").value.trim(); search(true); });
  $("#facetBody").addEventListener("click", onFacetClick);
  $("#clearFilters").addEventListener("click", () => {
    Object.assign(state, { status: "any", grade: "", has_diagram: false, has_solution: false });
    MULTI.forEach((k) => state[k].clear());
    renderFacets();
    search(true);
  });
  $("#grid").addEventListener("click", onGridClick);
  $("#moreBtn").addEventListener("click", () => search(false));
  $("#exDialog").addEventListener("click", onDialogClick);
  $("#basketBtn").addEventListener("click", () => openSheet(true));
  $("#sheetClose").addEventListener("click", () => openSheet(false));
  $("#scrim").addEventListener("click", () => { openSheet(false); $("#filters").classList.remove("open"); });
  $("#sheetBody").addEventListener("input", onSheetInput);
  $("#sheetBody").addEventListener("change", onSheetInput);
  $("#sheetBody").addEventListener("click", onSheetClick);
  $("#filtersToggle").addEventListener("click", () => { $("#filters").classList.add("open"); $("#scrim").hidden = false; });
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !/INPUT|TEXTAREA/.test(document.activeElement.tagName)) { e.preventDefault(); $("#q").focus(); }
    if (e.key === "Escape" && $("#sheet").classList.contains("open")) openSheet(false);
  });
}
boot();
