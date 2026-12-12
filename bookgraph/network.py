"""Network statistics of a book's character graph, for the web app's Analysis tab and the corpus comparison.

The graph: every character with at least one relationship is a node; every relationship is an undirected edge
(unweighted for the structural measures; `weight` gives node strength). Plain Python, no networkx: the largest
graph in the corpus has a few hundred nodes, so all-pairs BFS is instant.

Conventions follow networkx: average clustering counts nodes of degree < 2 as 0; path lengths and diameter are
measured on the largest connected component; modularity uses the S4 (Louvain) communities.
"""
from __future__ import annotations

import math
from collections import Counter, deque


def _bfs(adj: dict, s: str) -> dict:
    dist = {s: 0}
    q = deque([s])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)
    return dist


def _components(adj: dict) -> list[set]:
    seen, comps = set(), []
    for s in adj:
        if s not in seen:
            c = set(_bfs(adj, s))
            seen |= c
            comps.append(c)
    return sorted(comps, key=len, reverse=True)


def _betweenness(adj: dict) -> dict:
    """Brandes (unweighted), normalised like networkx for undirected graphs: / ((n-1)(n-2)/2)."""
    bc = dict.fromkeys(adj, 0.0)
    for s in adj:
        stack, pred = [], {v: [] for v in adj}
        sigma, dist = dict.fromkeys(adj, 0), {s: 0}
        sigma[s] = 1
        q = deque([s])
        while q:
            v = q.popleft()
            stack.append(v)
            for w in adj[v]:
                if w not in dist:
                    dist[w] = dist[v] + 1
                    q.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    pred[w].append(v)
        delta = dict.fromkeys(adj, 0.0)
        while stack:
            w = stack.pop()
            for v in pred[w]:
                delta[v] += sigma[v] / sigma[w] * (1 + delta[w])
            if w != s:
                bc[w] += delta[w]
    n = len(adj)
    scale = 1 / ((n - 1) * (n - 2)) if n > 2 else 0.0  # sum over ordered pairs counted twice -> undirected norm
    return {v: b * scale for v, b in bc.items()}


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def network_stats(characters: list[dict], relations: list[dict]) -> dict:
    names = {c["id"]: c["name"] for c in characters}
    community = {c["id"]: c.get("community") for c in characters}
    adj: dict[str, set] = {}
    strength: Counter = Counter()
    for r in relations:
        a, b = r["a"], r["b"]
        if a == b or a not in names or b not in names:
            continue
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
        strength[a] += r.get("weight", 0)
        strength[b] += r.get("weight", 0)
    n = len(adj)
    if n < 3:
        return {"nodes": n}
    m = sum(len(v) for v in adj.values()) // 2
    deg = {v: len(nb) for v, nb in adj.items()}

    # clustering
    local, tri_total, triples = {}, 0, 0
    for v, nb in adj.items():
        k = len(nb)
        nbl = list(nb)
        t = sum(1 for i in range(k) for j in range(i + 1, k) if nbl[j] in adj[nbl[i]])
        local[v] = 2 * t / (k * (k - 1)) if k >= 2 else 0.0
        tri_total += t
        triples += k * (k - 1) // 2
    avg_clustering = sum(local.values()) / n
    transitivity = tri_total / triples if triples else 0.0  # each triangle counted at its 3 corners

    # components, distances (largest component)
    comps = _components(adj)
    lcc = comps[0]
    sub = {v: adj[v] & lcc for v in lcc}
    dist_sum, pairs, diameter, closeness = 0, 0, 0, {}
    for s in sub:
        d = _bfs(sub, s)
        tot = sum(d.values())
        dist_sum += tot
        pairs += len(d) - 1
        diameter = max(diameter, max(d.values()))
        closeness[s] = (len(d) - 1) / tot if tot else 0.0
    avg_path = dist_sum / pairs if pairs else None

    # degree assortativity over edges (both directions, as networkx)
    xs, ys = [], []
    for a, nb in adj.items():
        for b in nb:
            xs.append(deg[a])
            ys.append(deg[b])
    assort = _pearson(xs, ys)

    # modularity of the S4 communities
    comm_edges, comm_deg = Counter(), Counter()
    for v in adj:
        comm_deg[community.get(v)] += deg[v]
        for w in adj[v]:
            if community.get(v) == community.get(w):
                comm_edges[community.get(v)] += 1  # counted twice
    modularity = sum(comm_edges[c] / (2 * m) - (comm_deg[c] / (2 * m)) ** 2 for c in comm_deg)
    comm_sizes = Counter(community.get(v) for v in adj)

    # small-world comparison against an Erdos-Renyi graph with the same n and mean degree
    k_mean = 2 * m / n
    c_rand = k_mean / (n - 1)
    l_rand = math.log(n) / math.log(k_mean) if k_mean > 1 else None
    sigma = ((avg_clustering / c_rand) / (avg_path / l_rand)
             if c_rand and l_rand and avg_path and avg_clustering else None)

    bc = _betweenness(adj)
    hub = max(deg, key=lambda v: (deg[v], strength[v]))
    hist = Counter(deg.values())
    r4 = lambda x: None if x is None else round(x, 4)  # noqa: E731
    nodes = sorted(({"id": v, "degree": deg[v], "strength": round(strength[v], 3), "betweenness": r4(bc[v]),
                     "closeness": r4(closeness.get(v)), "clustering": r4(local[v]), "community": community.get(v)}
                    for v in adj), key=lambda x: (-x["degree"], -x["strength"]))
    return {
        "nodes": n, "edges": m, "mean_degree": r4(k_mean), "max_degree": deg[hub], "hub": names[hub],
        "hub_share": r4(deg[hub] / (n - 1)), "density": r4(2 * m / (n * (n - 1))),
        "avg_clustering": r4(avg_clustering), "transitivity": r4(transitivity),
        "components": len(comps), "lcc_share": r4(len(lcc) / n), "avg_path": r4(avg_path), "diameter": diameter,
        "assortativity": r4(assort), "modularity": r4(modularity),
        "communities": sum(1 for s in comm_sizes.values() if s >= 2),
        "community_sizes": sorted(([c, s] for c, s in comm_sizes.items() if c is not None), key=lambda x: -x[1]),
        "mean_strength": r4(sum(strength.values()) / n), "random_clustering": r4(c_rand),
        "random_path": r4(l_rand), "small_world_sigma": r4(sigma),
        "degree_hist": sorted([k, c] for k, c in hist.items()),
        "node_stats": nodes,
    }
