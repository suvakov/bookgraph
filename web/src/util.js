// Small shared helpers: escaping, colors, formatting.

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
