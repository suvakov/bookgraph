// Small shared helpers: escaping, colors, formatting.

export const REPO = "https://github.com/suvakov/bookgraph";
export const GITHUB_ICON = '<svg viewBox="0 0 16 16" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0 0 16 8c0-4.42-3.58-8-8-8z"/></svg>';

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

export const h = (strings, ...vals) =>
  strings.reduce((out, s, i) => out + s + (i < vals.length ? vals[i] ?? "" : ""), "");

// Community palette (colorblind-friendly-ish, distinct on white); -1 = grey.
const PALETTE = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#b07aa1", "#edc948", "#9c755f", "#ff9da7", "#86bcb6"];
export const communityColor = (c) => (c < 0 ? "#9aa0a6" : PALETTE[c % PALETTE.length]);

// Sentiment -1..1 -> red / grey / green.
export function sentimentColor(s) {
  if (s == null || Number.isNaN(s)) return "#b8bcc2";
  const t = Math.max(-1, Math.min(1, s));
  const grey = [184, 188, 194], red = [214, 69, 65], green = [46, 158, 92];
  const to = t < 0 ? red : green, k = Math.abs(t);
  const c = grey.map((g, i) => Math.round(g + (to[i] - g) * k));
  return `rgb(${c.join(",")})`;
}

export const fmtSent = (s) => (s == null ? "–" : (s > 0 ? "+" : "") + s.toFixed(2));

export const TYPE_GROUPS = {
  family: { label: "Family", types: ["parent_child", "siblings", "spouses", "engaged", "family_other"] },
  romance: { label: "Romance", types: ["romantic"] },
  friends: { label: "Friends & allies", types: ["friends", "allies"] },
  enemies: { label: "Enemies & rivals", types: ["enemies", "rivals"] },
  hierarchy: { label: "Hierarchy", types: ["master_servant", "leader_follower", "mentor_student", "owner_pet"] },
  other: { label: "Other", types: ["acquaintances", "other", ""] },
};
export const typeGroupsOf = (rel) => {
  const ts = rel.types?.length ? rel.types : [""];
  return Object.entries(TYPE_GROUPS)
    .filter(([, g]) => ts.some((t) => g.types.includes(t)))
    .map(([k]) => k);
};
export const isFamily = (rel) => rel.types?.some((t) => TYPE_GROUPS.family.types.includes(t));
export const prettyType = (t) => t.replace(/_/g, " ");

export const KIND_LABEL = { dialogue: "dialogue", action: "action", thought: "thought", letter: "letter", mention: "mention" };

// Plain-text normalization with an index map back to the original string, for quote finding.
export function normMap(text) {
  let out = "";
  const map = [];
  let prevSpace = false;
  for (let i = 0; i < text.length; i++) {
    let ch = text[i];
    if ("“”«»„\"".includes(ch)) ch = '"';
    else if ("‘’‚`".includes(ch)) ch = "'";
    else if ("—–-".includes(ch)) ch = "-";
    if (/\s/.test(ch)) {
      if (prevSpace) continue;
      ch = " ";
      prevSpace = true;
    } else prevSpace = false;
    out += ch.toLowerCase();
    map.push(i);
  }
  return { out, map };
}
