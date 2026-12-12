from bookgraph.network import network_stats


def _graph(edges, communities=None):
    ids = sorted({x for e in edges for x in e})
    chars = [{"id": i, "name": i.upper(), "community": (communities or {}).get(i, 0)} for i in ids]
    rels = [{"a": a, "b": b, "weight": 1.0} for a, b in edges]
    return chars, rels


def test_triangle_with_tail():
    # a-b-c triangle, d hangs off c (values checked against networkx)
    s = network_stats(*_graph([("a", "b"), ("b", "c"), ("a", "c"), ("c", "d")]))
    assert (s["nodes"], s["edges"]) == (4, 4)
    assert s["mean_degree"] == 2.0
    assert abs(s["avg_clustering"] - 0.5833) < 1e-3   # (1 + 1 + 1/3 + 0) / 4
    assert abs(s["transitivity"] - 0.6) < 1e-6         # 3 * 1 triangle / 5 connected triples
    assert abs(s["avg_path"] - 8 / 6) < 1e-3
    assert s["diameter"] == 2
    assert s["hub"] == "C" and s["max_degree"] == 3
    bc = {x["id"]: x["betweenness"] for x in s["node_stats"]}
    assert abs(bc["c"] - 2 / 3) < 1e-3 and bc["a"] == 0
    assert s["degree_hist"] == [[1, 1], [2, 2], [3, 1]]


def test_two_communities_modularity_and_components():
    edges = [("a", "b"), ("b", "c"), ("a", "c"), ("d", "e"), ("e", "f"), ("d", "f"), ("c", "d"), ("x", "y")]
    comm = {"a": 0, "b": 0, "c": 0, "d": 1, "e": 1, "f": 1, "x": 2, "y": 2}
    s = network_stats(*_graph(edges, comm))
    assert s["components"] == 2 and abs(s["lcc_share"] - 6 / 8) < 1e-6
    assert s["communities"] == 3
    assert s["modularity"] > 0.4
