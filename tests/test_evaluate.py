from bookgraph.evaluate import GoldIndex, descriptor_types, evaluate_system

GOLD = {
    "characters": [
        {"name": "Peter Pan", "aliases": ["Peter"]},
        {"name": "Wendy Moira Angela Darling", "aliases": ["Wendy"]},
        {"name": "Mrs. Darling"},
        {"name": "Captain Hook", "aliases": ["Hook"]},
        {"name": "the pirates", "group": True},
    ],
    "optional": ["Napoleon"],
    "relations": [
        {"a": "Peter", "b": "Wendy", "types": ["friends", "romantic"], "tier": 1},
        {"a": "Mrs. Darling", "b": "Wendy", "types": ["parent_child"], "tier": 1},
        {"a": "Peter", "b": "Hook", "types": ["enemies"], "tier": 1},
        {"a": "Hook", "b": "the pirates", "types": ["leader_follower"], "tier": 2},
    ],
}


def test_descriptor_types():
    assert descriptor_types(["mother", "daughter"]) == {"parent_child"}
    assert descriptor_types(["enemies"]) == {"enemies"}
    assert descriptor_types(["captain", "crew"]) == {"leader_follower"}
    assert descriptor_types(["whatever"]) == {"other"}


def test_gold_index_resolution():
    gi = GoldIndex(GOLD)
    assert gi.resolve(["Peter"]) == "Peter Pan"
    assert gi.resolve(["The Pirates"]) == "the pirates"
    assert gi.resolve(["Napoleon"]) == "__optional__"
    assert gi.resolve(["Smee"]) is None


def test_evaluate_system_counts():
    gi = GoldIndex(GOLD)
    sysd = {
        "characters": [
            {"id": "1", "name": "Peter", "names": ["Peter"]},
            {"id": "2", "name": "Wendy", "names": ["Wendy"]},
            {"id": "3", "name": "Peter Pan", "names": ["Peter Pan"]},  # duplicate
            {"id": "4", "name": "Hook", "names": ["Hook"]},
            {"id": "5", "name": "Napoleon", "names": ["Napoleon"]},  # optional: ignored
            {"id": "6", "name": "Smee", "names": ["Smee"]},  # false positive
        ],
        "relations": [
            {"a": "1", "b": "2", "types": {"friends"}, "weight": 9},
            {"a": "1", "b": "4", "types": {"parent_child"}, "weight": 8},  # wrong type, wrong family claim
            {"a": "4", "b": "6", "types": {"leader_follower"}, "weight": 5},
        ],
    }
    cache = {}
    r = evaluate_system(GOLD, gi, sysd, cache, book=None)
    c, rel = r["characters"], r["relations"]
    assert c["duplicates"] == 1 and "Smee" in c["false_positives"]
    assert c["recall"] == 3 / 5 and c["recall_individuals"] == 3 / 4
    assert rel["recall"] == 2 / 4 and rel["recall_individuals"] == 2 / 3
    assert rel["type_accuracy"] == 1 / 2
    assert rel["wrong_family"] == ["Peter Pan – Captain Hook: parent_child"]
    assert rel["k"] == 3 and rel["precision_at_k"] == 2 / 3  # Hook–Smee: Smee is not in gold
