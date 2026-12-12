from bookgraph.s6_refine import apply_corrections, build_draft, draft_text

G = {
    "characters": [
        {"id": "c001", "name": "Wendy", "aliases": [], "description": "girl"},
        {"id": "c002", "name": "Mrs. Darling", "aliases": [], "description": "mother"},
        {"id": "c003", "name": "Peter", "aliases": [], "description": "boy"},
    ],
    "relations": [
        {"a": "c001", "b": "c002", "sentiment": 0.5, "weight": 1.0, "facts": {}, "evidence": ["e1", "e2"]},
        {"a": "c001", "b": "c003", "sentiment": 0.4, "weight": 0.8, "facts": {}, "evidence": ["e3"]},
    ],
    "evidence": [
        # "Wendy is the daughter of Mrs. Darling": text orientation src->dst, canonical a parent_of b
        {"id": "e1", "type": "fact", "src": "c001", "dst": "c002", "a": "c002", "b": "c001",
         "rel_type": "parent_of", "rel_reversed": True},
        {"id": "e2", "type": "interaction"},
        {"id": "e3", "type": "fact", "src": "c001", "dst": "c003", "a": "c001", "b": "c003",
         "rel_type": "parent_of", "rel_reversed": False},
    ],
}
SYN = {"relations": {
    "c001-c002": {"label": "daughter and mother", "types": ["parent_child"], "disputed": []},
    "c001-c003": {"label": "friends", "types": ["friends"],
                  "disputed": [{"evidence": "e3", "reason": "make-believe"}]},
}}


def corr(**kw):
    base = {"op": "fix_relation", "a": None, "b": None, "name": None, "types": [], "label": None,
            "sentiment": None, "reason": "r", "para": "p00001", "quote": "q", "status": "exact", "refs_ok": True}
    return {**base, **kw}


def test_draft_uses_canonical_orientation_and_drops_disputed():
    d = build_draft(G, SYN)
    assert d["relations"]["c001-c002"]["facts"] == ["Mrs. Darling parent_of Wendy"]
    assert d["relations"]["c001-c003"]["facts"] == []  # disputed in S5
    assert "Mrs. Darling parent_of Wendy" in draft_text(d)


def test_apply_fix_add_remove():
    d = build_draft(G, SYN)
    out = apply_corrections(d, [
        corr(a="c002", b="c001", label="mother and daughter", types=["parent_child"], sentiment=0.7),
        corr(op="add_relation", a="c002", b="c003", label="fears him", types=["enemies"], sentiment=-0.4),
        corr(op="remove_relation", a="c001", b="c003"),
        corr(op="add_relation", a="c002", b="c003", status="unverified", label="ignored"),
    ])
    r = out["relations"]["c001-c002"]  # reversed pair maps onto the existing key
    assert r["label"] == "mother and daughter" and r["facts"] == [] and r["patches"]
    assert out["relations"]["c002-c003"]["label"] == "fears him"
    assert out["relations"]["c002-c003"]["source"] == "s6"
    assert "c001-c003" in out["relations"] and out["doubts"][0]["b"] == "c003"  # removals are only doubts
    assert d["relations"]["c001-c002"]["label"] == "daughter and mother"  # input untouched


def test_noop_fix_is_marked():
    d = build_draft(G, SYN)
    c = corr(a="c001", b="c002", label="daughter and mother", types=["parent_child"], sentiment=0.5)
    out = apply_corrections(d, [c])
    assert c.get("noop") and "patches" not in out["relations"]["c001-c002"]


def test_family_guard():
    from bookgraph.s5_synthesize import family_guard
    parent = {"id": "e1", "type": "fact", "rel_type": "parent_of"}
    sib = {"id": "e2", "type": "fact", "rel_type": "sibling_of"}
    assert family_guard(["parent_child"], [parent], set()) == (["parent_child"], [])
    t, notes = family_guard(["parent_child", "friends"], [parent], {"e1"})  # only parent fact disputed
    assert t == ["friends"] and "no undisputed parent fact" in notes[0]
    t, _ = family_guard(["parent_child", "master_servant"], [], set())  # a nurse: no parent fact
    assert t == ["master_servant"]
    t, notes = family_guard(["siblings", "parent_child"], [parent, sib], set())
    assert t == ["siblings"] and "siblings" in notes[0]
    assert family_guard(["parent_child"], [], set())[0] == ["other"]
