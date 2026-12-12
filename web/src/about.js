// "How this was made": the extraction pipeline, quality scores and the portrait generator.
import { esc, h, REPO } from "./util.js";

const STAGES = {
  s0: { name: "Cast list", llm: true,
    what: "A long-context model reads the whole book once and lists its characters with their aliases and epithets." },
  s1: { name: "Passage extraction", llm: true,
    what: "The book is cut into chunks of a few thousand words. For each chunk a model lists every interaction (who, to whom, dialogue / action / thought, sentiment), stated facts such as family ties, and physical descriptions. Each item must carry a verbatim quote and its paragraph id." },
  s2: { name: "Quote check", llm: false,
    what: "Every quote is looked up in the paragraph it cites: exact match first, then a tolerant match. Items whose quote is not in the book are dropped. No model is involved." },
  s3: { name: "Name resolution", llm: true,
    what: "Names that are not in the cast (\"the boy\", a nickname) are matched to known characters; unclear cases are decided by a model with the passages in front of it." },
  s4: { name: "Aggregation", llm: false,
    what: "Evidence is merged per pair of characters: weights from how often they interact, sentiment, a per-chapter timeline, and communities (Louvain clustering). No model is involved." },
  s5: { name: "Synthesis", llm: true,
    what: "For every pair that interacts more than once, and for each main character, a model writes the label, summary, arc and traits. Every sentence has to cite evidence ids, and the citations are checked." },
  s6: { name: "Whole-book review", llm: true,
    what: "A long-context model reads the whole book next to the draft graph and proposes fixes: missing relationships, wrong types, doubtful links. Its quotes are verified like S1's, and the affected pairs are synthesized again." },
};

const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)}%`);
const money = (x) => (x == null ? "" : x < 0.01 ? "< $0.01" : `$${x.toFixed(2)}`);

function stageStats(id, s) {
  const t = s?.stats || {};
  switch (id) {
    case "s0": return t.cast ? `${t.cast} characters listed` : "";
    case "s1": return t.chunks ? `${t.chunks} chunks → ${t.items} evidence items` : "";
    case "s2": return t.items ? `${t.items} quotes kept: ${t.exact} exact, ${t.items - t.exact} approximate` : "";
    case "s3": return t.characters ? `${t.characters} characters after merging · ${t.decisions} model decisions` : "";
    case "s5": return t.relations ? `${t.relations} relationships written · ${t.revised} rewritten after the review` : "";
    case "s6": return t.rounds ? `${t.rounds} review rounds · ${t.fixes} verified fixes` : "";
    default: return "";
  }
}

// The configured model chain for a stage: primary, then fallbacks, each with its pinned provider and price.
function modelChain(models) {
  if (!models?.length) return "";
  return `<ol class="chain">${models.map((x) => h`<li class="${x.role}">
    <span class="chain-role">${x.role === "primary" ? "Primary" : x.role === "reviewer" ? "Reviewer" : "Fallback"}</span>
    <b>${esc(x.label)}</b> <code>${esc(x.id)}</code>
    <span class="muted">${x.provider ? `via ${esc(x.provider)}` : ""}${x.price ? ` · ${esc(x.price)}` : ""}</span></li>`).join("")}</ol>`;
}

function settingsLine(st) {
  if (!st) return "";
  const parts = [`max ${Number(st.max_tokens).toLocaleString()} output tokens`, `temperature ${st.temperature}`,
    st.reasoning ? `reasoning ${st.reasoning}` : null, st.structured_output, `${st.retries} retries, ${st.timeout_s} s timeout`];
  return parts.filter(Boolean).map(esc).join(" · ");
}

const pretty = (o) => esc(JSON.stringify(o, null, 2));

// "Details": settings, what the model is given, fixed parameters, the system prompts and the JSON schemas.
function stageDetails(id, m) {
  if (!m) return "";
  const rows = [];
  if (m.settings) rows.push(["Call settings", settingsLine(m.settings)]);
  if (m.review_settings) rows.push(["Reviewer settings", settingsLine(m.review_settings)]);
  if (m.input) rows.push(["The model is given", esc(m.input)]);
  for (const [k, v] of m.params || []) rows.push([esc(k), esc(v)]);
  const prompts = (m.prompts || []).map((p) => h`<details class="sub"><summary>System prompt <code>${esc(p.name)}</code>
      <span class="muted">${p.text.split(/\s+/).length} words</span></summary><pre class="code-block">${esc(p.text)}</pre></details>`).join("");
  const schemas = (m.schemas || []).map((s) => h`<details class="sub"><summary>JSON schema <code>${esc(s.name)}</code>
      <span class="muted">${Object.keys(s.schema.properties || {}).length} fields${s.schema.$defs ? `, ${Object.keys(s.schema.$defs).length} nested types` : ""}</span></summary>
      <pre class="code-block">${pretty(s.schema)}</pre></details>`).join("");
  if (!rows.length && !prompts && !schemas) return "";
  return h`<details class="stage-more"><summary>Details${prompts || schemas ? ": prompt, schema and settings" : ""}</summary>
    <dl class="facts-grid detail-grid">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
    ${prompts}${schemas}
    ${prompts ? `<p class="muted small">Placeholders like <code>{{narrator_rule}}</code> are filled per book. The user message carries the text itself.</p>` : ""}
  </details>`;
}

function pipelineSection(data, method) {
  const st = Object.fromEntries((data?.pipeline?.stages || []).map((s) => [s.id, s]));
  const ms = method?.stages || {};
  const items = Object.entries(STAGES).map(([id, m]) => {
    const s = st[id];
    const used = s?.models?.length ? `<span class="muted small">Used for this book:</span> ` +
      s.models.map((x) => `<span class="model">${esc(x.model)}${x.calls ? ` <i>× ${x.calls}</i>` : ""}</span>`).join(" ")
      : m.llm ? "" : `<span class="model plain">no model, plain code</span>`;
    const stats = stageStats(id, s);
    return h`<li class="stage ${m.llm ? "llm" : "code"}">
      <div class="stage-id">${id.toUpperCase()}</div>
      <div class="stage-body">
        <div class="stage-head"><b>${m.name}</b> ${s?.cost ? `<span class="muted small">${money(s.cost)}</span>` : ""}</div>
        <p>${esc(m.what)}</p>
        ${used ? `<div class="stage-used">${used}</div>` : ""}
        ${modelChain(ms[id]?.models)}
        ${stats ? `<div class="stage-stats">${esc(stats)}</div>` : ""}
        ${stageDetails(id, ms[id])}
      </div></li>`;
  }).join("");
  const cost = data?.pipeline?.cost_known;
  return h`<section>
    <h3>Extraction pipeline</h3>
    <p class="lead">A single zero-shot prompt over a whole novel misses minor characters and invents details. Here the book is read
      passage by passage, every claim is tied to a quote that is checked against the text, and only then summarized and reviewed.
      Models are cheap or free ones served by OpenRouter${method?.routing ? `: ${esc(method.routing.replace(/^OpenRouter, /, ""))}` : "."}
      Each step lists the models it is configured with (the first one that works is used) and which of them actually ran for this book.</p>
    <ol class="stages">${items}</ol>
    ${cost != null ? `<p class="muted small">Model cost for this book: about ${money(cost)} (synthesis calls not counted).</p>` : ""}
  </section>`;
}

function evalSection(data) {
  const e = data?.eval;
  if (!e?.pipeline) return "";
  const rows = [
    ["Characters found (recall)", "char_recall"],
    ["Characters correct (precision)", "char_precision"],
    ["Gold relationships found", "rel_recall"],
    ["Relationship types right", "type_accuracy"],
    ["Top relationships correct", "precision_at_k"],
    ["Evidence fully supports claim", "evidence_supported"],
  ];
  const bar = (v, cls) => `<div class="bar-row"><div class="bar ${cls}">${v == null ? "" : `<span style="width:${Math.round(v * 100)}%"></span>`}</div>
    <em>${v == null ? "n/a" : pct(v)}</em></div>`;
  const baseName = (e.baseline_name || "").startsWith("chargraph") ? "chargraph-style prompt" : "one prompt over the whole book";
  return h`<section>
    <h3>How good is it?</h3>
    <p class="lead">Scored against a hand-made gold set (${e.gold.characters} characters, ${e.gold.relations} relationships),
      next to the best zero-shot baseline (${baseName}, scored the same way).</p>
    <div class="scores">
      <div class="score-legend"><span class="k pipe"></span>this pipeline <span class="k base"></span>zero-shot baseline</div>
      ${rows.map(([label, k]) => h`<div class="score-row"><div class="score-label">${label}</div>
        <div class="score-bars">${bar(e.pipeline[k], "pipe")}${bar(e.baseline?.[k], "base")}</div></div>`).join("")}
    </div>
    <p class="muted small">Evidence support was judged by a different model on a random sample of 49 items.</p>
  </section>`;
}

// What rendered the portraits, from graph.json's `portraits` block (bookgraph/portraits.py RENDER).
export function imageModel(p) {
  if (!p) return null;
  const known = { "black-forest-labs/flux-3-1-image": ["FLUX 3.1", "Black Forest Labs"] };
  const [name, by] = known[p.model] || [p.model, ""];
  const st = p.settings || {};
  const price = p.price_per_image ? ` · $${p.price_per_image} per image` : "";
  return { name, by, short: `${name} via OpenRouter`,
    runs: `<a href="https://openrouter.ai/${esc(p.model)}" target="_blank" rel="noopener">OpenRouter</a> Images API,
      provider pinned to ${esc(p.provider || "the cheapest")}${price}`,
    settings: `${esc(st.resolution || "")} · quality ${esc(st.quality || "default")} · 4:5 portrait (1:1 for animals and groups)` };
}

function portraitSection(data, method) {
  const p = data?.portraits;
  const m = imageModel(p);
  if (!m) return "";
  const cost = p.cost != null ? ` · ${p.count} portraits for $${p.cost.toFixed(2)}` : "";
  return h`<section>
    <h3>Portraits</h3>
    <p class="lead">Character pictures are generated from what the book itself says about each character.</p>
    <dl class="facts-grid">
      <dt>Image model</dt><dd><b>${esc(m.name)}</b>${m.by ? ` (${esc(m.by)})` : ""} <code>${esc(p.model)}</code></dd>
      <dt>Runs on</dt><dd>${m.runs}${cost}</dd>
      <dt>Settings</dt><dd>${m.settings}</dd>
      <dt>Prompts by</dt><dd>${esc(p.prompt_model || "DeepSeek V4.1 Flash")}, from the physical descriptions quoted in the book</dd>
      <dt>Checked by</dt><dd>Claude Haiku 5.5, which rewrites prompts that carry over the book's caricature of ethnicity,
        religion or disability, sexualised descriptions, or drug use and gore</dd>
      ${p.style ? `<dt>Style</dt><dd>${esc(p.style)}</dd>` : ""}
    </dl>
    <p class="muted small">Only lasting traits are used. Details from the final chapter are left out when earlier ones exist,
      so characters who grow up at the end are shown as they are for most of the story. Where the book says little,
      the model fills in from the character's role, so treat the pictures as illustrations, not evidence.
      Click a portrait to see the exact prompt.</p>
    ${method?.stages?.portraits ? `<div class="stage-body flat">${modelChain([...(method.stages.portraits.models || []), ...(method.stages.portraits.review_models || [])])}
      ${stageDetails("portraits", method.stages.portraits)}</div>` : ""}
  </section>`;
}

function webSection(data) {
  const kb = (n) => (n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.round(n / 1e3)} kB`);
  const size = data?._bytes ? ` (${kb(data._bytes)} for this book)` : "";
  return h`<section>
    <h3>The web app</h3>
    <p class="lead">A static site: no server, no database and no tracking. Everything is precomputed by <code>bookgraph export</code>
      and read as JSON files, so it can be served from GitHub Pages or opened from a folder.</p>
    <dl class="facts-grid detail-grid">
      <dt>Source code</dt><dd><a href="${REPO}" target="_blank" rel="noopener">${REPO.replace("https://", "")}</a>:
        the pipeline, prompts, evaluation and this app. The README has the setup, the models and the cost per book.</dd>
      <dt>Built with</dt><dd><a href="https://vitejs.dev" target="_blank" rel="noopener">Vite</a> and plain JavaScript, no framework.
        <a href="https://js.cytoscape.org" target="_blank" rel="noopener">Cytoscape.js</a> draws the graph;
        <a href="https://d3js.org/d3-force" target="_blank" rel="noopener">d3-force</a> runs the live physics layout.
        Charts are hand-written SVG.</dd>
      <dt>Data per book</dt><dd><code>graph.json</code>${esc(size)}: characters, relationships, every evidence quote with its paragraph,
        communities, network measures, and the pipeline record shown above. <code>ch/&lt;n&gt;.json</code>: chapter text for the reader,
        loaded when opened. <code>portraits/</code>: JPEGs (960 px) with the prompts.</dd>
      <dt>Shared files</dt><dd><code>index.json</code> (library, network measures for Compare), <code>method.json</code>
        (models, prompts and schemas on this page)</dd>
      <dt>Graph</dt><dd>Node colour = community (Louvain), size = importance, shape = person / group / animal / other being.
        Line colour = sentiment, width = interaction weight, dashed = family, dotted = added by the S6 review.</dd>
      <dt>Spoiler-safe</dt><dd>"Read up to" cuts the graph, weights and evidence at a chapter.</dd>
      <dt>Evidence</dt><dd>Every summary sentence cites quotes; a citation opens the chapter at that paragraph with the quote highlighted.
        ✓ = found verbatim, ≈ = matched approximately.</dd>
      <dt>Analysis</dt><dd>Degree, clustering, path length, modularity, assortativity, betweenness and closeness, computed at export
        in Python (checked against networkx); the Compare page puts all books side by side.</dd>
      <dt>Links</dt><dd>Every view has its own URL (<code>#/b/&lt;book&gt;/c/&lt;character&gt;</code>, <code>/r/&lt;pair&gt;</code>,
        <code>/e/&lt;evidence&gt;</code>, <code>/analysis</code>, <code>#/compare</code>), so it can be shared.</dd>
      <dt>Devices</dt><dd>Light and dark themes; on phones the side panel becomes a bottom sheet and the filters a popover.</dd>
    </dl>
  </section>`;
}

export function aboutHtml(data, method) {
  return h`<div class="about">
    <h2>How this was made</h2>
    ${data ? `<p class="muted">${esc(data.book.title)} · ${esc(data.book.author)} ·
      <a href="${esc(data.book.source)}" target="_blank" rel="noopener">Project Gutenberg #${data.book.id}</a></p>` : ""}
    ${pipelineSection(data, method)}
    ${evalSection(data)}
    ${portraitSection(data, method)}
    ${webSection(data)}
  </div>`;
}

export function portraitHtml(c, data) {
  const m = c.portrait_meta || {};
  const p = data.portraits || {};
  let prompt = m.prompt || "";
  const style = prompt.indexOf(" Style:");
  const bg = prompt.indexOf(" Background:");
  const subject = prompt.slice(0, bg > 0 ? bg : style > 0 ? style : undefined);
  const background = bg > 0 ? prompt.slice(bg + 13, style > bg ? style : undefined) : "";
  return h`<div class="portrait-view">
    <img src="${c.portraitUrl}" alt="Portrait of ${esc(c.name)}">
    <div class="pv-info">
      <h2>${esc(c.name)}</h2>
      ${c.role ? `<p class="role">${esc(c.role)}</p>` : ""}
      <h3>Prompt</h3>
      <p class="prompt">${esc(subject)}</p>
      ${background ? `<p class="prompt-bg"><b>Background</b> ${esc(background)}</p>` : ""}
      <dl class="facts-grid">
        <dt>Model</dt><dd>${esc(imageModel(p)?.short || p.model || "")}</dd>
        <dt>Settings</dt><dd>${[m.width && m.height ? `${m.width}×${m.height}` : m.aspect_ratio,
          p.settings?.quality ? `quality ${p.settings.quality}` : p.steps ? `${p.steps} steps` : "",
          m.seed != null ? `seed ${m.seed}` : "", m.cost ? `$${m.cost}` : ""].filter(Boolean).map(esc).join(" · ")}</dd>
        ${m.review ? `<dt>Adjusted</dt><dd>${esc(m.review)}</dd>` : ""}
        <dt>From the book</dt><dd>${m.stated_details ?? 0} stated physical detail${m.stated_details === 1 ? "" : "s"}
          ${m.stated_details ? "" : " (appearance inferred from the role)"}</dd>
        ${p.style ? `<dt>Style</dt><dd>${esc(p.style)}</dd>` : ""}
      </dl>
    </div>
  </div>`;
}
