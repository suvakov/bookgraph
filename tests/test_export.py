from bookgraph.export import communities


def ch(i, imp, kind="person"):
    return {"id": i, "importance": imp, "kind": kind}


def rel(a, b, w):
    return {"a": a, "b": b, "weight": w}


def test_two_cliques_with_a_hub():
    # Two tight groups joined only through a protagonist with weak ties to both.
    chars = [ch("hero", 1.0)] + [ch(f"a{i}", 0.5) for i in range(4)] + [ch(f"b{i}", 0.4) for i in range(4)] + [ch("lone", 0.1)]
    rels = [rel(f"a{i}", f"a{j}", 0.9) for i in range(4) for j in range(i + 1, 4)]
    rels += [rel(f"b{i}", f"b{j}", 0.9) for i in range(4) for j in range(i + 1, 4)]
    rels += [rel("hero", "a0", 0.3), rel("hero", "b0", 0.2), rel("hero", "a1", 0.3)]
    c = communities(chars, rels)
    assert len({c[f"a{i}"] for i in range(4)}) == 1
    assert len({c[f"b{i}"] for i in range(4)}) == 1
    assert c["a0"] != c["b0"]
    assert c["hero"] == c["a0"]  # joins the side it is most tied to
    assert c["lone"] == -1  # no ties -> isolated
    assert c["a0"] == 0  # largest community first (hero + 4)


def test_deterministic():
    chars = [ch(f"n{i}", 1 - i / 10) for i in range(6)]
    rels = [rel("n0", "n1", 1), rel("n1", "n2", 1), rel("n3", "n4", 1), rel("n4", "n5", 1), rel("n2", "n3", 0.1)]
    assert communities(chars, rels) == communities(chars, rels)
