"""Dependency-free graph algorithms on the canonical typed Graph and node vectors.

All functions are read-only. Predicates select the projection; parallel relations
normally collapse to one neighbour (minimum cost for shortest paths/forests).
Degree counts preserve distinct relation occurrences; longest paths use maximum
parallel cost. A direction of "both" means an undirected projection except where
a function explicitly documents total directed incidences. Results include isolated nodes.
Ordered edge-occurrence algorithms are standalone stdlib APIs: duplicate triples
and evidence ordering remain available without importing the typed Graph.
These are small reference implementations, not Neo4j GDS compatibility APIs.
"""
from __future__ import annotations

import hashlib, heapq, json, math, random
from collections import Counter, deque
from graphlib import CycleError, TopologicalSorter
from itertools import combinations, count

# Raw edge-occurrence algorithms need only the standard library. Typed graph
# constructors, dependency ordering and vector codecs are imported on demand.

__all__ = [
    "a_star",
    "a_star_trace",
    "all_pairs_shortest_paths",
    "all_simple_paths",
    "article_rank",
    "articulation_points",
    "bellman_ford",
    "betweenness_centrality",
    "breadth_first",
    "breadth_first_trace",
    "biconnected_components",
    "bipartite_partition",
    "bridges",
    "celf",
    "clique_count",
    "centrality_ranking",
    "closeness_centrality",
    "collapse_reciprocal",
    "clustering_coefficient",
    "common_ancestors",
    "conductance",
    "core_numbers",
    "critical_path",
    "cycle_basis",
    "dag_inventory",
    "dag_longest_paths",
    "degree_centrality",
    "degree_counts",
    "delta_stepping",
    "density",
    "dependency_report",
    "depth_first",
    "depth_first_trace",
    "dijkstra",
    "dijkstra_trace",
    "directed_cycle",
    "directed_steiner_tree",
    "distance_summary",
    "edge_articulation_points",
    "edge_collapse_reciprocal",
    "edge_cycle_basis",
    "edge_directed_cycle",
    "edge_dominators",
    "edge_potential_drops",
    "edge_signed_balance",
    "edge_transitivity_witness",
    "eigenvector_centrality",
    "eulerian_trail",
    "filtered_node_similarity",
    "floyd_warshall",
    "fast_random_projection",
    "graph_anti_automorphism",
    "graph_automorphism",
    "graph_isomorphism",
    "graph_matrices",
    "global_minimum_cut",
    "greedy_coloring",
    "hamiltonian_path",
    "harmonic_centrality",
    "hits",
    "hopcroft_karp",
    "immediate_dominators",
    "k_core",
    "k_spanning_tree",
    "katz_score",
    "katz_walk_score",
    "label_propagation",
    "link_scores",
    "longest_selected_shortest_path",
    "louvain",
    "maximal_cliques",
    "maximum_clique",
    "maximum_flow",
    "maximum_independent_set",
    "maximum_k_cut",
    "minimum_cost_maximum_flow",
    "minimum_spanning_forest",
    "minimum_spanning_forest_trace",
    "multi_source_dijkstra",
    "modularity",
    "neighbors",
    "node_similarity",
    "numeric_search",
    "pagerank",
    "path_centralities",
    "prize_collecting_steiner_tree",
    "proper_coloring_count",
    "random_walk",
    "relation_cycles",
    "rooted_tree",
    "same_community",
    "shortest_path",
    "simrank",
    "speaker_listener_label_propagation",
    "strongly_connected_components",
    "subgraph_isomorphism",
    "topological_order",
    "transitive_closure",
    "transitive_reduction",
    "transitivity_witness",
    "traveling_salesman",
    "tree_lca",
    "tree_partition_distance",
    "tree_partitions",
    "triangle_count",
    "weakly_connected_components",
    "weisfeiler_lehman_hash",
    "weighted_bipartite_matching",
    "weighted_rms",
    "yen_shortest_paths",
]


# Dictionary-edge algorithms preserve the existing witness and deterministic ordering contracts.
def relation_cycles(edges, *, limit=5):
    """Representative cycles, reported and never fatal: a graph with guesses and refutations need not be a DAG."""
    out = {}
    for edge in edges:
        out.setdefault(edge["source"], []).append(edge["target"])
    colour, found = {}, []
    for start in sorted(out):
        if colour.get(start):
            continue
        stack, path = [(start, iter(sorted(out[start])))], [start]
        colour[start] = 1
        while stack and len(found) < limit:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                colour[node] = 2
                stack.pop()
                path.pop()
            elif colour.get(child) == 1:
                found.append(path[path.index(child):] + [child])
            elif not colour.get(child):
                colour[child] = 1
                path.append(child)
                stack.append((child, iter(sorted(out.get(child, ())))))
    return found

def topological_order(edges):
    """Order nodes so each edge's source comes before its target.

    On success ``cycle`` is None and ``order`` lists every node that appears as a source or target; on a
    cycle, ``order`` is empty and ``cycle`` is the node list (first node repeated at the end). Ask the core
    ``order`` instead when the acyclic remainder should still be ordered.
    """
    predecessors = {}
    for edge in edges:
        predecessors.setdefault(edge["source"], set())
        predecessors.setdefault(edge["target"], set()).add(edge["source"])
    sorter = TopologicalSorter({key: sorted(values) for key, values in predecessors.items()})
    try:
        sorter.prepare()
    except CycleError as error:
        return {"order": [], "cycle": list(error.args[1])}
    ordered = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        ordered.extend(ready)
        sorter.done(*ready)
    return {"order": ordered, "cycle": None}


# Occurrence-preserving algorithms accept ordered triples, not Graph's deduplicated edges.
def _occurrence_input(edges, keys):
    """Validate generic ordered edge occurrences without deduplicating them."""
    edges = list(edges)
    if any(not isinstance(edge, (tuple, list)) or len(edge) != 3
           or any(not isinstance(item, str) or not item for item in edge) for edge in edges):
        raise ValueError("expected nonempty string (source, predicate, target) occurrences")
    keys = [(p, s, t) for s, p, t in edges] if keys is None else list(keys)
    if len(keys) != len(edges):
        raise ValueError("one ordering key required per edge occurrence")
    return edges, keys


def edge_potential_drops(edges, potentials):
    """Return source minus target scalar value in the original occurrence order.

    Reversing one reference edge negates that entry; a self-loop has zero drop.
    Values must be finite and present for both endpoints. This is only an
    oriented difference, not a constitutive flow law or a unit conversion.
    """
    edges, _ = _occurrence_input(edges, None)
    if not isinstance(potentials, dict) or any(not isinstance(node, str) or not node for node in potentials):
        raise ValueError("expected a map of nonempty node IDs to scalar values")
    values = {node: _number(value) for node, value in potentials.items()}
    if any(node not in values for source, _, target in edges for node in (source, target)):
        raise ValueError("missing endpoint potential")
    return [_number(values[source] - values[target]) for source, _, target in edges]


def edge_signed_balance(edges, fluxes, *, nodes=()):
    """Net signed inflow at each node, retaining every edge occurrence.

    Positive flux means source-to-target; negative means the reverse.
    Each occurrence subtracts its flux at source and adds it at target.
    Reversing a reference edge and negating its value preserves the balance.
    Self-loops contribute zero; optional extra nodes represent isolates.
    Inputs have common units chosen by the caller; no physical law is inferred.
    """
    edges, _ = _occurrence_input(edges, None)
    if isinstance(nodes, (str, bytes)) or isinstance(fluxes, (str, bytes)):
        raise ValueError("nodes and fluxes must be collections")
    nodes, fluxes = list(nodes), [_number(value) for value in fluxes]
    if any(not isinstance(node, str) or not node for node in nodes):
        raise ValueError("nonempty string node IDs required")
    if len(fluxes) != len(edges):
        raise ValueError("one signed flux required per edge occurrence")
    terms = {node: [] for node in nodes}
    for (source, _, target), flux in zip(edges, fluxes, strict=True):
        terms.setdefault(source, [])
        terms.setdefault(target, [])
        if source != target:
            terms[source].append(-flux)
            terms[target].append(flux)
    try:
        return {node: _number(math.fsum(values)) for node, values in terms.items()}
    except OverflowError as exc:
        raise ValueError("node balance must be finite") from exc


def edge_collapse_reciprocal(edges, directions, *, keys=None):
    """Indices retained after folding only declared mutual/undirected relations.

    Retain all low-to-high occurrences when both orientations exist; otherwise
    retain the original orientation. Self-loops and directed relations remain.
    Optional keys determine output order; the input rows are never modified.
    """
    edges, keys = _occurrence_input(edges, keys)
    if not isinstance(directions, dict):
        raise ValueError("directions must be an object")
    mutual = {"mutual", "undirected"}
    directed = {"forward", "directed"}
    for name, direction in directions.items():
        if not isinstance(name, str) or not name:
            raise ValueError("direction keys must be non-empty strings")
        if not isinstance(direction, str) or direction not in mutual | directed:
            raise ValueError(f"unknown direction {direction!r}")
    buckets = {}
    kept = []
    for index, (source, relation, target) in enumerate(edges):
        if directions.get(relation, "directed") not in mutual or source == target:
            kept.append(index)
            continue
        if source <= target:
            low, high, side = source, target, "low"
        else:
            low, high, side = target, source, "high"
        buckets.setdefault((relation, low, high), {"low": [], "high": []})[side].append(index)
    for key in sorted(buckets):
        bucket = buckets[key]
        if bucket["low"] and bucket["high"]:
            kept.extend(bucket["low"])
        else:
            kept.extend(bucket["low"])
            kept.extend(bucket["high"])
    kept.sort(key=keys.__getitem__)
    return kept


def edge_transitivity_witness(edges, *, keys=None):
    """Indices of a two-step directed path missing its distinct-endpoint chord.

    Return None if no such witness exists in the selected occurrence list.
    Return-to-start paths are deliberately excluded; they are cycles, not
    missing non-reflexive chords. Relations are not implicitly filtered.
    Keys and original indices determine the same deterministic tie order
    used by evidence consumers. Absence in this input is not proof of falsity.
    """
    edges, keys = _occurrence_input(edges, keys)
    present = {(source, target) for source, _, target in edges}
    by_source = _adjacency_by_source(edges)
    winner = None
    for index, (source, _, middle) in enumerate(edges):
        for follow in by_source.get(middle, ()):
            nxt = edges[follow][2]
            if source == nxt:
                continue
            if (source, nxt) in present:
                continue
            key = (keys[index], index, keys[follow], follow)
            if winner is None or key < winner[0]:
                winner = (key, index, follow)
    return None if winner is None else list(winner[1:])


def _cycle_key(indices, keys):
    return [keys[index] for index in indices]


def _canonical_cycle(indices, keys):
    sequences = (list(indices), list(reversed(indices)))
    candidates = []
    for sequence in sequences:
        for offset in range(len(sequence)):
            candidates.append(sequence[offset:] + sequence[:offset])
    return min(candidates, key=lambda sequence: _cycle_key(sequence, keys))


def edge_cycle_basis(edges, *, keys=None):
    """Fundamental basis of an undirected edge-occurrence multigraph.

    Each (source, predicate, target) occurrence remains distinct, including
    reciprocal edges, parallel copies and loops. Isolated nodes do not affect
    the basis; counts refer to incident nodes. Return original edge indices,
    in canonical walk order, and E-V+C. Optional comparable occurrence keys
    preserve caller-specific deterministic tie ordering without importing
    evidence metadata into this algorithm.
    """
    edges, keys = _occurrence_input(edges, keys)
    adjacent = {}
    for index, edge in enumerate(edges):
        source, target = edge[0], edge[2]
        adjacent.setdefault(source, []).append((target, index))
        if source != target:
            adjacent.setdefault(target, []).append((source, index))
    for node in adjacent:
        adjacent[node].sort(key=lambda item: (item[0], keys[item[1]], item[1]))
    used, visited, parent, parent_edge = set(), set(), {}, {}
    found = []

    def absorb(start):
        stack = [start]
        while True:
            if not stack:
                break
            node = stack[-1]
            stepped = False
            for neighbor, index in adjacent[node]:
                if index in used:
                    continue
                used.add(index)
                if neighbor not in visited:
                    visited.add(neighbor)
                    parent[neighbor] = node
                    parent_edge[neighbor] = index
                    stack.append(neighbor)
                    stepped = True
                    break
                cycle = []
                if neighbor != node:
                    current = node
                    while True:
                        cycle.append(parent_edge[current])
                        current = parent[current]
                        if current == neighbor:
                            break
                cycle.append(index)
                found.append(_canonical_cycle(cycle, keys))
                stepped = True
                break
            if not stepped:
                stack.pop()

    components = 0
    for start in sorted(adjacent):
        if start in visited:
            continue
        components += 1
        visited.add(start)
        parent[start] = None
        absorb(start)
    edge_count = len(edges)
    node_count = len(adjacent)
    independent = edge_count - node_count + components
    found.sort(key=lambda cycle: _cycle_key(cycle, keys))
    return {
        "counts": {"components": components, "edges": edge_count, "nodes": node_count},
        "cycles": found,
        "independent_cycles": independent,
    }


def _adjacency_by_source(edges):
    adjacent = {}
    for index, edge in enumerate(edges):
        adjacent.setdefault(edge[0], []).append(index)
    return adjacent


def _incoming_by_target(edges):
    incoming = {}
    for index, edge in enumerate(edges):
        incoming.setdefault(edge[2], []).append(index)
    return incoming


def _shortest_directed_length(edges, adjacent):
    """Fewest edges in a simple directed cycle, counting a self-loop as one."""
    best = None
    for start in sorted(adjacent):
        dist = {start: 0}
        queue = [start]
        head = 0
        while True:
            if head >= len(queue):
                break
            node = queue[head]
            head += 1
            for index in adjacent.get(node, ()):
                nxt = edges[index][2]
                step = dist[node] + 1
                if nxt == start:
                    if best is None or step < best:
                        best = step
                    continue
                if nxt not in dist:
                    dist[nxt] = step
                    queue.append(nxt)
    return best


def _distance_toward(edges, incoming, goal):
    """Shortest-path distance to ``goal``, by breadth-first search on reversed edges."""
    dist = {goal: 0}
    queue = [goal]
    head = 0
    while True:
        if head >= len(queue):
            break
        node = queue[head]
        head += 1
        for index in incoming.get(node, ()):
            prev = edges[index][0]
            if prev not in dist:
                dist[prev] = dist[node] + 1
                queue.append(prev)
    return dist


def _distances_toward_all(edges, incoming):
    nodes = []
    seen = set()
    for edge in edges:
        for node in (edge[0], edge[2]):
            if node not in seen:
                seen.add(node)
                nodes.append(node)
    toward = {}
    for node in nodes:
        toward[node] = _distance_toward(edges, incoming, node)
    return toward


def _girth_edge(edges, toward, length, keys):
    """Minimum edge that lies on some simple cycle of ``length`` edges."""
    chosen = None
    best_rank = None
    need = length - 1
    for index, edge in enumerate(edges):
        back = toward[edge[0]].get(edge[2])
        if back is None or back != need:
            continue
        rank = (keys[index], index)
        if best_rank is None or rank < best_rank:
            best_rank = rank
            chosen = index
    return chosen


def _shortest_return(edges, adjacent, toward, origin, length, keys):
    """Lexicographically smallest shortest path from the far end back to the start."""
    goal = edges[origin][0]
    node = edges[origin][2]
    indices = [origin]
    left = length - 1
    while True:
        if left == 0:
            break
        here = toward[goal][node]
        picked = None
        picked_rank = None
        for index in adjacent.get(node, ()):
            nxt = edges[index][2]
            dist_nxt = toward[goal].get(nxt)
            if dist_nxt is None or dist_nxt != here - 1:
                continue
            rank = (keys[index], index)
            if picked_rank is None or rank < picked_rank:
                picked_rank = rank
                picked = index
        indices.append(picked)
        node = edges[picked][2]
        left -= 1
    return indices


def _directed_search(edges, adjacent, length, keys):
    incoming = _incoming_by_target(edges)
    toward = _distances_toward_all(edges, incoming)
    origin = _girth_edge(edges, toward, length, keys)
    return _shortest_return(edges, adjacent, toward, origin, length, keys)


def edge_directed_cycle(edges, *, keys=None):
    """Indices of a shortest simple directed cycle, or None.

    Preserve occurrences and directions, prefer shortest length then the
    least rotated sequence of (key, occurrence index). Self-loops count as
    one and parallel forward edges alone are not a cycle. Do not enumerate
    exponentially many tied paths.
    """
    edges, keys = _occurrence_input(edges, keys)
    adjacent = _adjacency_by_source(edges)
    length = _shortest_directed_length(edges, adjacent)
    if length is None:
        return None
    return _directed_search(edges, adjacent, length, keys)


def _occurrence_adjacency(edges):
    outward, inward = {}, {}
    for edge in edges:
        outward.setdefault(edge[0], set()).add(edge[2])
        inward.setdefault(edge[2], set()).add(edge[0])
    return (
        {node: sorted(values) for node, values in outward.items()},
        {node: sorted(values) for node, values in inward.items()},
    )


def _reverse_postorder(starts, outward):
    """Iterative DFS forest in reverse finish order, preserving neighbor order."""
    seen, post = set(), []
    for start in starts:
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(outward.get(start, ())))]
        while stack:
            node, children = stack[-1]
            for child in children:
                if child not in seen:
                    seen.add(child)
                    stack.append((child, iter(outward.get(child, ()))))
                    break
            else:
                post.append(node)
                stack.pop()
    post.reverse()
    return post


def _intersect(left, right, idom, index):
    while left != right:
        while index[left] > index[right]:
            left = idom[left]
        while index[right] > index[left]:
            right = idom[right]
    return left


def _immediate_dominators(roots, edges):
    """Iterative Cooper–Harvey–Kennedy immediate dominators, rooted at a virtual entry."""
    super_root = object()
    outward, inward = _occurrence_adjacency(edges)
    outward[super_root] = list(roots)
    for root in roots:
        inward[root] = [super_root, *inward.get(root, ())]
    order = _reverse_postorder((super_root,), outward)
    index = {node: position for position, node in enumerate(order)}
    idom = {super_root: super_root}
    changed = True
    while True:
        if not changed:
            break
        changed = False
        for node in order:
            if node is super_root:
                continue
            ready = [item for item in inward.get(node, ()) if item in idom]
            new_idom = ready[0]
            for other in ready[1:]:
                new_idom = _intersect(other, new_idom, idom, index)
            if node not in idom or idom[node] != new_idom:
                idom[node] = new_idom
                changed = True
    return {node: None if idom[node] is super_root else idom[node] for node in order if node is not super_root}


def undirected_low_links(adj, *, blocks=False):
    """One iterative undirected low-link traversal shared by all cut queries."""
    rank = {n: i for i, n in enumerate(adj)}
    discover, low, parent = {}, {}, {}
    children = Counter()
    points, cuts, components, edges = set(), [], [], []
    for start in adj:
        if start in discover:
            continue
        discover[start] = low[start] = len(discover)
        if blocks and not adj[start]:
            components.append([start])
        stack = [(start, iter(adj[start]))]
        while stack:
            node, neighbors = stack[-1]
            other = next(neighbors, None)
            if other is None:
                stack.pop()
                if node not in parent:
                    if children[node] > 1:
                        points.add(node)
                    continue
                p = parent[node]
                low[p] = min(low[p], low[node])
                if low[node] > discover[p]:
                    cuts.append(tuple(sorted((p, node), key=rank.__getitem__)))
                if low[node] >= discover[p]:
                    if p in parent:
                        points.add(p)
                    if blocks:
                        vertices = set()
                        while edges:
                            edge = edges.pop()
                            vertices.update(edge)
                            if edge == (p, node):
                                break
                        components.append(sorted(vertices, key=rank.__getitem__))
            elif other not in discover:
                parent[other] = node
                children[node] += 1
                discover[other] = low[other] = len(discover)
                if blocks:
                    edges.append((node, other))
                stack.append((other, iter(adj[other])))
            elif parent.get(node) != other and discover[other] < discover[node]:
                low[node] = min(low[node], discover[other])
                if blocks:
                    edges.append((node, other))
    return {
        "bridges": sorted(cuts, key=lambda e: (rank[e[0]], rank[e[1]])),
        "articulation_points": [n for n in adj if n in points],
        "biconnected_components": sorted(components, key=lambda group: [rank[n] for n in group]),
    }


def edge_dominators(edges, roots, *, nodes=()):
    """Multi-entry immediate dominators and affected reachable vertices.

    A virtual entry connects all declared roots. Return the idom mapping
    (None for a vertex immediately dominated by the virtual entry), dominated
    sets including the vertex itself, and separately unreachable vertices.
    Repeated edges do not affect reachability. Explicit isolated roots count.
    """
    edges, _ = _occurrence_input(edges, None)
    if isinstance(roots, (str, bytes)) or isinstance(nodes, (str, bytes)):
        raise ValueError("roots and nodes must be collections of IDs")
    roots, nodes = list(roots), list(nodes)
    if not roots or any(not isinstance(n, str) or not n for n in roots + nodes):
        raise ValueError("nonempty string roots and node IDs required")
    roots = sorted(set(roots))
    declared = set(nodes) | set(roots) | {n for s, _, t in edges for n in (s, t)}
    idom = _immediate_dominators(roots, edges)
    children = {node: [] for node in idom}
    for node, parent in idom.items():
        if parent is not None:
            children[parent].append(node)
    # Iterative postorder, no recursive depth limit.
    dominated = {}
    stack = [(node, False) for node, parent in idom.items() if parent is None]
    while stack:
        node, visited = stack.pop()
        if visited:
            dominated[node] = sorted([node, *(n for child in children[node]
                                              for n in dominated[child])])
        else:
            stack.append((node, True))
            stack.extend((child, False) for child in children[node])
    return {"immediate_dominators": idom, "dominated": dominated,
            "unreachable": sorted(declared - idom.keys())}


def edge_articulation_points(edges, *, nodes=()):
    """Articulation vertices of the simple undirected occurrence projection."""
    edges, _ = _occurrence_input(edges, None)
    if isinstance(nodes, (str, bytes)):
        raise ValueError("nodes must be a collection of IDs")
    adj = {n: set() for n in nodes}
    if any(not isinstance(n, str) or not n for n in adj):
        raise ValueError("nonempty string node IDs required")
    for s, _, t in edges:
        adj.setdefault(s, set())
        adj.setdefault(t, set())
        if s != t:
            adj[s].add(t)
            adj[t].add(s)
    return sorted(undirected_low_links(adj)["articulation_points"])


def _predicate_selection(predicates):
    if isinstance(predicates, (str, bytes)):
        raise ValueError("predicates must be a collection of relation names")
    try:
        allowed = None if predicates is None else frozenset(predicates)
    except TypeError as exc:
        raise ValueError("predicates must be a collection of relation names") from exc
    if allowed is not None and any(not isinstance(p, str) or not p for p in allowed):
        raise ValueError("invalid predicate")
    return allowed


def _edges(graph, predicates):
    graph.validate()
    allowed = _predicate_selection(predicates)
    return [edge for edge in graph.edges if allowed is None or edge[1] in allowed]


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("expected finite numeric weight")
    try:
        value = float(value)
    except OverflowError as exc:
        raise ValueError("expected finite numeric weight") from exc
    if not math.isfinite(value):
        raise ValueError("expected finite numeric weight")
    return value


def _adjacency(graph, predicates, direction, weights=None, *, nonnegative=False):
    if direction not in ("out", "in", "both"):
        raise ValueError("invalid direction")
    adj = {node: {} for node in graph.nodes}
    for s, p, t in _edges(graph, predicates):
        edge = (s, p, t)
        if weights is not None and edge not in weights:
            raise ValueError("missing edge weight")
        w = 1.0 if weights is None else _number(weights[edge])
        if nonnegative and w < 0:
            raise ValueError("negative edge weight")
        if direction in ("out", "both"):
            adj[s][t] = min(w, adj[s].get(t, w))
        if direction in ("in", "both"):
            adj[t][s] = min(w, adj[t].get(s, w))
    return adj


def _simple(graph, predicates):
    adj = _adjacency(graph, predicates, "both")
    for node, neighbors in adj.items():
        neighbors.pop(node, None)
    return adj


def _require_node(adj, node):
    if node not in adj:
        raise ValueError("unknown node")


def _integer(value, name, minimum):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


def _add(a, b):
    return _number(a + b)


def _path_result(adj, dist, predecessor):
    return {
        "distance": {node: dist.get(node) for node in adj},
        "predecessor": {node: predecessor.get(node) for node in adj},
    }


def _depth_first(adj, start, events=None):
    seen, result, stack = {start}, [], [(node, start) for node in reversed(adj[start])]
    if events is not None:
        events.append({"kind": "visit", "node": start, "parent": None, "depth": 0})
    depth = {start: 0}
    while stack:
        node, parent = stack.pop()
        if node in seen:
            if events is not None:
                events.append({"kind": "seen", "node": node, "parent": parent})
            continue
        seen.add(node)
        result.append(node)
        depth[node] = depth[parent] + 1
        if events is not None:
            events.append({"kind": "visit", "node": node, "parent": parent, "depth": depth[node]})
        stack.extend((other, node) for other in reversed(adj[node]))
    return result


def depth_first(graph, start, *, predicates=None, direction="out"):
    """DFS visit order, excluding start, with insertion-ordered tie breaking."""
    adj = _adjacency(graph, predicates, direction)
    _require_node(adj, start)
    return _depth_first(adj, start)


def _breadth_first(adj, start, events=None):
    seen, result, queue = {start}, [], deque([(start, None)])
    depth = {start: 0}
    while queue:
        node, parent = queue.popleft()
        if events is not None:
            events.append({"kind": "visit", "node": node, "parent": parent, "depth": depth[node]})
        for other in adj[node]:
            if other in seen:
                if events is not None:
                    events.append({"kind": "seen", "node": other, "parent": node})
                continue
            seen.add(other)
            result.append(other)
            depth[other] = depth[node] + 1
            if events is not None:
                events.append({"kind": "discover", "node": other, "parent": node, "depth": depth[other]})
            queue.append((other, node))
    return result, depth


def breadth_first(graph, start, *, predicates=None, direction="out"):
    """BFS visit order, excluding start, with insertion-ordered tie breaking."""
    adj = _adjacency(graph, predicates, direction)
    _require_node(adj, start)
    return _breadth_first(adj, start)[0]


def _search_trace(graph, start, predicates, direction, search):
    adj = _adjacency(graph, predicates, direction)
    _require_node(adj, start)
    events = []
    outcome = search(adj, start, events)
    order = outcome[0] if isinstance(outcome, tuple) else outcome
    return {"start": start, "nodes": list(adj),
            "edges": [{"source": node, "target": other}
                       for node, neighbors in adj.items() for other in neighbors],
            "events": events, "result": {"order": [start, *order]}}


def breadth_first_trace(graph, start, *, predicates=None, direction="out"):
    """Opt-in replay of breadth_first, with no second traversal.

    Events follow the real queue: visit (a node leaves the queue; parent is the
    neighbour that discovered it, None for start), discover (an unseen neighbour
    enters the queue) and seen (a neighbour already discovered, not queued again).
    depth counts projected arcs from start. result order is start followed by
    breadth_first. Parallel relations collapse to one neighbour.
    """
    return _search_trace(graph, start, predicates, direction, _breadth_first)


def depth_first_trace(graph, start, *, predicates=None, direction="out"):
    """Opt-in replay of depth_first, with no second traversal.

    Events follow the real stack: visit (a node is first reached and its
    neighbours are pushed; parent is the node whose neighbour list held it) and
    seen (a popped entry already visited, skipped exactly as depth_first skips it).
    depth counts parent links. result order is start followed by depth_first.
    """
    return _search_trace(graph, start, predicates, direction, _depth_first)


def _dijkstra(adj, start):
    return _multi_source_dijkstra(adj, (start,))


def _multi_source_dijkstra(adj, starts, *, events=None):
    for start in starts:
        _require_node(adj, start)
    seq = count()
    dist, parent = dict.fromkeys(starts, 0.0), {}
    queue = [(0.0, next(seq), start) for start in starts]
    while queue:
        cost, _, node = heapq.heappop(queue)
        if cost != dist[node]:
            if events is not None:
                events.append({"kind": "stale", "node": node, "cost": cost})
            continue
        if events is not None:
            events.append({"kind": "settle", "node": node, "cost": cost})
        for other, weight in adj[node].items():
            candidate = _add(cost, weight)
            previous = dist.get(other, math.inf)
            improved = candidate < previous
            if events is not None:
                events.append({"kind": "relax", "source": node, "target": other,
                               "weight": weight, "candidate": candidate,
                               "previous": None if previous == math.inf else previous,
                               "improved": improved})
            if improved:
                dist[other], parent[other] = candidate, node
                heapq.heappush(queue, (candidate, next(seq), other))
    return _path_result(adj, dist, parent)


def shortest_path(graph, start, goal, *, predicates=None, direction="out", weights=None):
    """One shortest node path from start to goal, or None when unreachable.

    The path uses the same projection and nonnegative costs as dijkstra.
    Equal-cost routes keep that search's predecessor choice. The caller
    does not receive an edge that the projection does not contain.
    """
    adj = _adjacency(graph, predicates, direction, weights, nonnegative=True)
    _require_node(adj, start)
    _require_node(adj, goal)
    result = _dijkstra(adj, start)
    return _restore_path(result["predecessor"], start, goal)


def longest_selected_shortest_path(graph, nodes, *, predicates=None, direction="out"):
    """Longest shortest unit-cost path among ordered pairs of selected nodes.

    Each earlier node is a source for the later nodes, as in nested calls to
    shortest_path without weights. Unreachable pairs are ignored; equal
    lengths retain the first pair and the same Dijkstra predecessor choices.
    One projection and one search per distinct source suffice. No result is cached.
    """
    selected = tuple(nodes)
    if len(selected) < 2:
        return None
    adj = _adjacency(graph, predicates, direction, nonnegative=True)
    for node in selected:
        _require_node(adj, node)
    best_distance = -1
    chosen = None
    seen_sources = set()
    for index, left in enumerate(selected[:-1]):
        # A repeated source has only a subset of its first occurrence's
        # later targets, so it cannot improve the strict first-pair maximum.
        if left in seen_sources:
            continue
        seen_sources.add(left)
        result = _dijkstra(adj, left)
        for right in selected[index + 1:]:
            distance = result["distance"][right]
            if distance is not None and distance > best_distance:
                best_distance = distance
                chosen = (result["predecessor"], left, right)
    return _restore_path(*chosen) if chosen is not None else None


def dijkstra(graph, start, *, predicates=None, direction="out", weights=None):
    """Nonnegative shortest distances and predecessors; unreachable = None.

    weights, if supplied, maps each selected (subject, predicate, object)
    to a finite cost. All selected edges are validated, including unreachable ones.
    """
    return _dijkstra(_adjacency(graph, predicates, direction, weights, nonnegative=True), start)


def dijkstra_trace(graph, start, *, predicates=None, direction="out", weights=None):
    """Opt-in replay of the canonical Dijkstra search, with no second solver.

    The projected nodes and directed weighted arcs retain insertion order; parallel
    relations collapse to their minimum cost. Events capture each real queue pop
    (settle or stale) and each examined arc (including rejected equal-cost relaxations).
    Replay starts with distance zero at start and None elsewhere. Only improved
    relaxations change distance and predecessor; stale pops never settle a node.
    Result is the ordinary dijkstra result. Trace memory scales with actual search
    work; ordinary dijkstra does not allocate events.
    """
    adj = _adjacency(graph, predicates, direction, weights, nonnegative=True)
    events = []
    result = _multi_source_dijkstra(adj, (start,), events=events)
    return {"start": start, "nodes": list(adj),
            "edges": [{"source": node, "target": other, "weight": weight}
                      for node, neighbors in adj.items() for other, weight in neighbors.items()],
            "events": events, "result": result}


def multi_source_dijkstra(graph, sources, *, predicates=None, direction="out", weights=None):
    """Distances and predecessor forest from the nearest of nonempty sources.

    A single shared priority queue, not repeated Dijkstra. The sources have
    distance zero and no predecessor. Equal costs retain the first discovery
    in source / adjacency order. With unit costs this is multi-source BFS
    in distance semantics; unreachable values are None.
    """
    if isinstance(sources, (str, bytes)):
        raise ValueError("sources must be a collection of IDs")
    starts = tuple(dict.fromkeys(sources))
    if not starts:
        raise ValueError("sources must be nonempty")
    adj = _adjacency(graph, predicates, direction, weights, nonnegative=True)
    return _multi_source_dijkstra(adj, starts)


def all_pairs_shortest_paths(graph, *, predicates=None, direction="out", weights=None):
    """All-pairs distances using BFS for unit costs, Dijkstra otherwise."""
    adj = _adjacency(graph, predicates, direction, weights, nonnegative=True)
    if weights is not None:
        return {node: _dijkstra(adj, node)["distance"] for node in adj}
    result = {}
    for node in adj:
        _, depth = _breadth_first(adj, node)
        result[node] = {other: float(depth[other]) if other in depth else None
                        for other in adj}
    return result


def bellman_ford(graph, start, *, predicates=None, direction="out", weights=None):
    """Shortest paths allowing negative costs; reject a reachable negative cycle."""
    adj = _adjacency(graph, predicates, direction, weights)
    _require_node(adj, start)
    edges = [(s, t, w) for s in adj for t, w in adj[s].items()]
    dist, parent = {start: 0.0}, {}
    for _ in range(len(adj) - 1):
        changed = False
        for s, t, w in edges:
            if s not in dist:
                continue
            candidate = _add(dist[s], w)
            if candidate < dist.get(t, math.inf):
                dist[t], parent[t] = candidate, s
                changed = True
        if not changed:
            break
    if any(s in dist and _add(dist[s], w) < dist.get(t, math.inf)
           for s, t, w in edges):
        raise ValueError("reachable negative cycle")
    return _path_result(adj, dist, parent)


def random_walk(graph, start, steps, *, predicates=None, direction="out", seed=0):
    """Uniform seeded walk; stops at a sink, includes the starting node."""
    _integer(steps, "steps", 0)
    adj = _adjacency(graph, predicates, direction)
    _require_node(adj, start)
    rng = random.Random(seed)
    result = [start]
    for _ in range(steps):
        neighbors = tuple(adj[result[-1]])
        if not neighbors:
            break
        result.append(rng.choice(neighbors))
    return result


def strongly_connected_components(graph, *, predicates=None):
    """Iterative Kosaraju, including singleton and isolated vertices."""
    adj = _adjacency(graph, predicates, "out")
    reverse = {node: [] for node in adj}
    for s in adj:
        for t in adj[s]:
            reverse[t].append(s)
    seen, result = set(), []
    order = {node: i for i, node in enumerate(adj)}
    for start in _reverse_postorder(adj, adj):
        if start in seen:
            continue
        seen.add(start)
        stack, component = [start], []
        while stack:
            node = stack.pop()
            component.append(node)
            for child in reverse[node]:
                if child not in seen:
                    seen.add(child)
                    stack.append(child)
        result.append(sorted(component, key=order.__getitem__))
    return sorted(result, key=lambda component: order[component[0]])


def transitive_closure(graph, predicate):
    """Positive-length reachability pairs for one explicitly selected predicate.

    Includes (v, v) only when a nonempty cycle exists. This is structural
    reachability, not authorization to assert arbitrary predicates as transitive.
    """
    adj = _adjacency(graph, (predicate,), "out")
    incoming = {node: set() for node in adj}
    for s in adj:
        for t in adj[s]:
            incoming[t].add(s)
    rank = {node: i for i, node in enumerate(adj)}
    result = []
    for node in adj:
        if not adj[node]:
            continue
        reached = set(_breadth_first(adj, node)[0])
        if node in incoming[node] or reached & incoming[node]:
            reached.add(node)
        # Sort only reached IDs when the estimated comparison work is below
        # a full scan. Dense results retain the linear insertion-order scan.
        if len(reached) * len(reached).bit_length() < len(adj):
            result.extend((node, other) for other in sorted(reached, key=rank.__getitem__))
        else:
            result.extend((node, other) for other in adj if other in reached)
    return result


def transitive_reduction(graph, predicate):
    """Unique DAG reduction pairs; never delete original assertions or evidence."""
    adj = _adjacency(graph, (predicate,), "out")
    from onto import dependency_order
    order = dependency_order(adj)  # prerequisites first; rejects cycles
    rank = {node: i for i, node in enumerate(order)}
    reachable, retained = {}, {}
    for node in order:
        covered, direct = set(), set()
        # A nearer prerequisite precedes its own prerequisites in reverse
        # topological order. Its reachability already covers redundant edges.
        for other in sorted(adj[node], key=rank.__getitem__, reverse=True):
            if other in covered:
                continue
            direct.add(other)
            covered.add(other)
            covered.update(reachable[other])
        reachable[node], retained[node] = covered, direct
    return [(s, t) for s in adj for t in adj[s] if t in retained[s]]


def dependency_report(graph, *, relation):
    """Count repeated assertions and witness alternate paths for one relation.

    Read typed nodes and original edge occurrences before Graph.link collapses
    duplicates. Witnesses use only edges of the DAG reduction. A cycle leaves
    reduction undefined. Reachability alone cannot justify removing a contract.
    """
    from onto import Graph
    from ontolib.knowledgegraph import build_graph

    if not isinstance(relation, str) or not relation.strip():
        raise ValueError("select one nonempty dependency relation")
    data = build_graph(graph["nodes"], graph["edges"])
    typed = Graph()
    for node in data["nodes"]:
        if not isinstance(node.get("type"), str) or not node["type"].strip():
            raise ValueError("each dependency node needs a type")
        typed.add(node["id"], node["type"])
    counts = Counter()
    for edge in data["edges"]:
        if not isinstance(edge.get("relation"), str) or not edge["relation"].strip():
            raise ValueError("each dependency edge needs a relation")
        if edge["relation"] == relation:
            s, t = edge["source"], edge["target"]
            counts[s, t] += 1
            typed.link(s, relation, t)
    duplicates = [{"source": s, "target": t, "count": n}
                  for (s, t), n in counts.items() if n > 1]
    try:
        retained = transitive_reduction(typed, relation)
    except CycleError as error:
        # dependency_order sorts prerequisites first, opposite the supplied arrows.
        return {"relation": relation, "duplicates": duplicates,
                "cycle": error.args[1][::-1], "redundant": None}

    reduced = {node: {} for node in typed.nodes}
    for s, t in retained:
        reduced[s][t] = 1
    redundant = []
    for source in reduced:
        targets = [t for t in typed.out(source) if t not in reduced[source]]
        if targets:
            parents = _dijkstra(reduced, source)["predecessor"]
            redundant.extend({"source": source, "target": t, "path": _restore_path(parents, source, t)}
                             for t in targets)
    return {"relation": relation, "duplicates": duplicates, "cycle": None, "redundant": redundant}


def common_ancestors(graph, nodes, *, predicate, parent_direction="out"):
    """All common and all lowest common ancestors of one or more DAG vertices.

    Select one declared ancestry predicate, never all relations by default.
    parent_direction="out" means child -> parent; "in" means parent -> child.
    An ancestor includes the vertex itself (distance zero). Depth is the longest
    root-to-node path in vertices (root = 1), distance the shortest number of
    selected edges. Multiple incomparable lowest common ancestors are retained.
    Missing links are unknown biological history, not proof of unrelatedness.
    Cycles anywhere in the selected projection raise CycleError.
    """
    if parent_direction not in ("out", "in"):
        raise ValueError("parent_direction must be out or in")
    if isinstance(nodes, (str, bytes)):
        raise ValueError("nodes must be a nonempty collection of IDs")
    requested = list(dict.fromkeys(nodes))
    if not requested:
        raise ValueError("nodes must be nonempty")
    parents = _adjacency(graph, (predicate,), parent_direction)
    for node in requested:
        _require_node(parents, node)
    from onto import dependency_order
    order = dependency_order(parents)
    depths = {}
    for node in order:
        depths[node] = 1 + max((depths[p] for p in parents[node]), default=0)
    distances = {node: _unweighted(parents, node)[0] for node in requested}
    common = set.intersection(*(set(row) for row in distances.values()))
    # The common set is upward closed: a non-lowest common ancestor must
    # have at least one immediate common child.
    above = {p for node in common for p in parents[node]}
    lowest = common - above
    return {
        "nodes": requested,
        "predicate": predicate,
        "parent_direction": parent_direction,
        "common_ancestors": [node for node in parents if node in common],
        "lowest_common_ancestors": [node for node in parents if node in lowest],
        "ancestor_distances": {node: {a: row[a] for a in parents if a in row}
                               for node, row in distances.items()},
        "depth": {node: depths[node] for node in parents},
        "max_depth": max(depths.values(), default=0),
    }


def pagerank(graph, *, predicates=None, direction="out", damping=0.85,
             tolerance=1e-10, max_iterations=200, personalization=None):
    """Unweighted PageRank; optional nonnegative personalization weights.

    Missing personalization keys have weight zero; unknown keys are rejected.
    Dangling mass is redistributed by the same teleportation distribution."""
    damping, tolerance = _number(damping), _number(tolerance)
    _integer(max_iterations, "max_iterations", 1)
    if not 0 <= damping < 1 or tolerance <= 0:
        raise ValueError("invalid PageRank parameters")
    adj = _adjacency(graph, predicates, direction)
    n = len(adj)
    if personalization is not None and not set(personalization) <= set(adj):
        raise ValueError("unknown personalization node")
    if not n:
        return {"scores": {}, "iterations": 0, "residual": 0.0, "converged": True}
    if personalization is None:
        prior = dict.fromkeys(adj, 1.0 / n)
    else:
        prior = {node: _number(personalization.get(node, 0)) for node in adj}
        if any(value < 0 for value in prior.values()) or not max(prior.values()):
            raise ValueError("personalization must have positive total nonnegative weight")
        scale = max(prior.values())
        total = math.fsum(value / scale for value in prior.values())
        prior = {node: value / scale / total for node, value in prior.items()}
    scores = prior.copy()
    for iteration in range(1, max_iterations + 1):
        dangling = math.fsum(scores[node] for node in adj if not adj[node])
        base = 1 - damping + damping * dangling
        updated = {node: base * prior[node] for node in adj}
        for node, neighbors in adj.items():
            if neighbors:
                share = damping * scores[node] / len(neighbors)
                for other in neighbors:
                    updated[other] += share
        residual = math.fsum(abs(updated[node] - scores[node]) for node in adj)
        scores = updated
        if residual <= tolerance:
            break
    return {"scores": scores, "iterations": iteration, "residual": residual,
            "converged": residual <= tolerance}


def _unweighted(adj, start):
    dist, sigma, parents = {start: 0}, {start: 1}, {start: []}
    queue, order = deque([start]), []
    while queue:
        node = queue.popleft()
        order.append(node)
        # Each neighbour shares this distance and the number of paths to node.
        next_distance, node_sigma = dist[node] + 1, sigma[node]
        for other in adj[node]:
            seen_distance = dist.get(other)
            if seen_distance is None:
                dist[other], sigma[other], parents[other] = next_distance, node_sigma, [node]
                queue.append(other)
            elif seen_distance == next_distance:
                sigma[other] += node_sigma
                parents[other].append(node)
    return dist, sigma, parents, order


def _path_centralities(graph, predicates, direction, measures):
    adj = _adjacency(graph, predicates, direction)
    results = {name: dict.fromkeys(adj, 0.0) if name == "betweenness" else {}
               for name in measures}
    closeness = results.get("closeness")
    harmonic = results.get("harmonic")
    betweenness = results.get("betweenness")
    for start in adj:
        if betweenness is None:
            _, distances = _breadth_first(adj, start)
        else:
            distances, sigma, parents, order = _unweighted(adj, start)
        if closeness is not None:
            reached, total = len(distances) - 1, sum(distances.values())
            closeness[start] = reached / total * reached / (len(adj) - 1) if total else 0.0
        if harmonic is not None:
            harmonic[start] = math.fsum(1 / d for d in distances.values() if d)
        if betweenness is not None:
            delta = dict.fromkeys(order, 0.0)
            for node in reversed(order):
                denominator, factor = sigma[node], 1 + delta[node]
                for parent in parents[node]:
                    delta[parent] += (sigma[parent] / denominator) * factor
                if node != start:
                    betweenness[node] += delta[node]
    if betweenness is not None and direction == "both":
        results["betweenness"] = {node: value / 2 for node, value in betweenness.items()}
    return results


def path_centralities(graph, *, predicates=None, direction="out"):
    """Return closeness, harmonic and betweenness maps from one unweighted traversal per node.

    Uses the same projection, scoring formulas and ordering as the individual
    APIs. The projection is local to the call; no graph state is cached.
    """
    return _path_centralities(graph, predicates, direction, ("closeness", "harmonic", "betweenness"))


def betweenness_centrality(graph, *, predicates=None, direction="out"):
    """Brandes, unweighted and unnormalized (unordered pairs for direction=both)."""
    return _path_centralities(graph, predicates, direction, ("betweenness",))["betweenness"]

def centrality_ranking(scores, *, limit=None):
    """Order a centrality map from high score to low, keeping ties.

    Rank is one plus the number of nodes with a strictly higher score.
    Nodes with the same score share that rank and then sort by id.
    A positive limit keeps every node whose score is at least the score
    of the node in that position, so a tie at the cutoff is not split.
    Isolated nodes stay in the ranking when the score map includes them.
    """
    if not isinstance(scores, dict):
        raise ValueError("scores must be a mapping")
    rows = []
    for node, score in scores.items():
        if not isinstance(node, str) or node == "":
            raise ValueError("score nodes must be nonempty ids")
        rows.append((node, _number(score)))
    rows.sort(key=lambda item: (-item[1], item[0]))
    ranked = []
    previous = None
    for position, (node, score) in enumerate(rows, 1):
        # The sorted order makes each score group contiguous. Its first
        # position is the competition rank; equal scores retain that rank.
        if position == 1 or score != previous:
            rank = position
        ranked.append({"node": node, "score": score, "rank": rank})
        previous = score
    if limit is None:
        return ranked
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    if not ranked:
        return []
    cutoff = ranked[min(limit, len(ranked)) - 1]["score"]
    return [row for row in ranked if row["score"] >= cutoff]


def closeness_centrality(graph, *, predicates=None, direction="out"):
    """Wasserman-Faust adjusted unweighted closeness; isolated nodes score zero."""
    return _path_centralities(graph, predicates, direction, ("closeness",))["closeness"]


def harmonic_centrality(graph, *, predicates=None, direction="out"):
    """Unnormalized sum of reciprocal finite nonzero shortest distances."""
    return _path_centralities(graph, predicates, direction, ("harmonic",))["harmonic"]

def node_similarity(graph, left, right, *, predicates=None, direction="out"):
    """Three binary-neighbourhood similarities; zero denominators yield None."""
    adj = _adjacency(graph, predicates, direction)
    _require_node(adj, left)
    _require_node(adj, right)
    return _node_similarity(adj, left, right)


def _node_similarity(adj, left, right):
    a, b = adj[left].keys(), adj[right].keys()
    common = len(a & b)
    union = len(a) + len(b) - common
    return {
        "jaccard": common / union if union else None,
        "overlap": common / min(len(a), len(b)) if a and b else None,
        "cosine": common / math.sqrt(len(a) * len(b)) if a and b else None,
    }


def link_scores(graph, left, right, *, predicates=None):
    """Undirected simple-neighbour link heuristics; scores are not probabilities."""
    adj = _simple(graph, predicates)
    _require_node(adj, left)
    _require_node(adj, right)
    if left == right:
        raise ValueError("link endpoints must differ")
    a, b = adj[left].keys(), adj[right].keys()
    common = a & b
    ordered = [node for node in adj if node in common]
    return {
        "common_neighbors": len(common),
        "total_neighbors": len(a | b),
        "adamic_adar": math.fsum(1 / math.log(len(adj[node])) for node in ordered),
        "resource_allocation": math.fsum(1 / len(adj[node]) for node in ordered),
        "preferential_attachment": len(a) * len(b),
    }


def _triangle_counts(adj):
    # The simple projection is symmetric: each undirected edge needs only
    # one intersection, whose count contributes to both endpoints.
    counts = dict.fromkeys(adj, 0)
    seen = set()
    for node, neighbors in adj.items():
        seen.add(node)
        if len(neighbors) < 2:
            continue
        keys = neighbors.keys()
        count = 0
        for other in neighbors:
            if other not in seen and len(adj[other]) > 1:
                common = len(keys & adj[other].keys())
                count += common
                counts[other] += common
        counts[node] += count
    return {node: count // 2 for node, count in counts.items()}


def triangle_count(graph, *, predicates=None):
    """Per-node and total triangles in a simple undirected projection."""
    per_node = _triangle_counts(_simple(graph, predicates))
    return {"per_node": per_node, "total": sum(per_node.values()) // 3}


def clustering_coefficient(graph, *, predicates=None):
    """Local undirected clustering coefficient; degree below two scores zero."""
    adj = _simple(graph, predicates)
    triangles = _triangle_counts(adj)
    return {node: 2 * triangles[node] / (len(neighbors) * (len(neighbors) - 1))
            if len(neighbors) > 1 else 0.0 for node, neighbors in adj.items()}


def core_numbers(graph, *, predicates=None):
    """Core number of every vertex in the simple undirected projection.

    Linear-time degree-bucket peeling (Batagelj-Zaversnik). Parallel edges
    and loops are collapsed/ignored by the existing simple projection.
    Isolated vertices have core number zero. Output follows graph node order.
    """
    adj = _simple(graph, predicates)
    degrees = {node: len(neighbors) for node, neighbors in adj.items()}
    if not degrees:
        return {}
    buckets = [[] for _ in range(max(degrees.values()) + 1)]
    for node, degree in degrees.items():
        buckets[degree].append(node)
    vertices, boundaries = [], []
    for bucket in buckets:
        boundaries.append(len(vertices))
        vertices.extend(bucket)
    position = {node: i for i, node in enumerate(vertices)}
    for v in vertices:
        for u in adj[v]:
            if degrees[u] <= degrees[v]:
                continue
            d, old = degrees[u], position[u]
            first = boundaries[d]
            w = vertices[first]
            if u != w:
                vertices[old], vertices[first] = w, u
                position[w], position[u] = old, first
            boundaries[d] += 1
            degrees[u] -= 1
    return degrees


def k_core(graph, k, *, predicates=None):
    """Vertices in the maximal induced simple undirected subgraph of min degree k."""
    _integer(k, "k", 0)
    return [node for node, core in core_numbers(graph, predicates=predicates).items()
            if core >= k]


def label_propagation(graph, *, predicates=None, max_iterations=100):
    """Deterministic asynchronous unweighted label propagation, not Louvain.

    Ties retain the current label if possible, otherwise use neighbour order.
    """
    _integer(max_iterations, "max_iterations", 1)
    adj = _simple(graph, predicates)
    labels = {node: node for node in adj}
    if not adj:
        return {"labels": labels, "iterations": 0, "converged": True}
    for iteration in range(1, max_iterations + 1):
        changed = False
        for node, neighbors in adj.items():
            votes = Counter(labels[other] for other in neighbors)
            if not votes:
                continue
            best = max(votes.values())
            if votes[labels[node]] == best:
                continue
            labels[node] = next(label for label in votes if votes[label] == best)
            changed = True
        if not changed:
            break
    return {"labels": labels, "iterations": iteration, "converged": not changed}


def greedy_coloring(graph, *, predicates=None):
    """Deterministic largest-degree-first proper coloring, not minimum coloring.

    Self-loops make a proper coloring impossible and are rejected.
    """
    adj = _adjacency(graph, predicates, "both")
    if any(node in neighbors for node, neighbors in adj.items()):
        raise ValueError("self-loop prevents proper coloring")
    colors = {}
    for node in sorted(adj, key=lambda node: -len(adj[node])):
        used = {colors[other] for other in adj[node] if other in colors}
        color = 0
        while color in used:
            color += 1
        colors[node] = color
    return colors


MAX_PROPER_COLORING_NODES = 12


def _coloring_key(adj):
    nodes = tuple(sorted(adj))
    edges = tuple(sorted(tuple(sorted((node, other))) for node in adj for other in adj[node] if node < other))
    return nodes, edges


def _contract_coloring(adj, left, right):
    merged = left + "\0" + right
    while merged in adj:
        merged += "\0"
    contracted = {}
    for node, neighbors in adj.items():
        if node in (left, right):
            continue
        contracted[node] = {merged if other in (left, right) else other for other in neighbors}
    contracted[merged] = (adj[left] | adj[right]) - {left, right}
    return contracted


def _proper_coloring_count(adj, colors, memo):
    key = _coloring_key(adj)
    if key in memo:
        return memo[key]
    edge = None
    for node in sorted(adj):
        if adj[node]:
            edge = (node, min(adj[node]))
            break
    if edge is None:
        result = colors ** len(adj)
    else:
        left, right = edge
        deleted = {node: set(neighbors) for node, neighbors in adj.items()}
        deleted[left].discard(right)
        deleted[right].discard(left)
        result = (
            _proper_coloring_count(deleted, colors, memo)
            - _proper_coloring_count(_contract_coloring(adj, left, right), colors, memo)
        )
    memo[key] = result
    return result


def proper_coloring_count(graph, colors, *, predicates=None):
    """Count proper colorings with ``colors`` labeled colors.

    Uses deletion-contraction on the simple undirected projection. The count
    is exact. A self-loop makes every coloring improper, so the count is 0.
    The implementation is limited to ``MAX_PROPER_COLORING_NODES`` nodes.
    """
    _integer(colors, "colors", 0)
    raw = _adjacency(graph, predicates, "both")
    if len(raw) > MAX_PROPER_COLORING_NODES:
        raise ValueError(f"proper coloring count is limited to {MAX_PROPER_COLORING_NODES} nodes")
    if any(node in neighbors for node, neighbors in raw.items()):
        return 0
    # Reuse the validated projection; a predicate iterator has already been consumed.
    adj = {node: set(neighbors) for node, neighbors in raw.items()}
    return _proper_coloring_count(adj, colors, {})


def minimum_spanning_forest(graph, *, predicates=None, weights=None):
    """Kruskal minimum spanning forest of the simple undirected cost projection."""
    adj = _adjacency(graph, predicates, "both", weights)
    forest, _ = _minimum_spanning_forest(adj)
    return forest


def minimum_spanning_forest_trace(graph, *, predicates=None, weights=None):
    """Replay Kruskal's actual edge decisions, with no second search.

    Each projected undirected non-loop edge is examined once, in ascending
    weight with stable insertion-order ties. Parallel and reciprocal relations
    collapse to their minimum cost. An accept event joins two components; a
    skip event leaves them unchanged because that edge would close a cycle.
    Components count all vertices, including isolated ones. Each event carries
    the post-decision component count; result is the ordinary forest result.
    """
    adj = _adjacency(graph, predicates, "both", weights)
    events = []
    result, _ = _minimum_spanning_forest(adj, events=events)
    return {"nodes": list(adj),
            "edges": [{key: event[key] for key in ("source", "target", "weight")}
                      for event in events],
            "events": events, "result": result}


def _minimum_spanning_forest(adj, *, events=None):
    """Reuse one validated projection; retain the final component lookup."""
    index = {node: i for i, node in enumerate(adj)}
    parent = {node: node for node in adj}
    size = dict.fromkeys(adj, 1)

    def root(node):
        while node != parent[node]:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    edges = [(w, s, t) for s in adj for t, w in adj[s].items() if index[s] < index[t]]
    result = []
    for w, s, t in sorted(edges, key=lambda edge: edge[0]):
        a, b = root(s), root(t)
        if a == b:
            if events is not None:
                events.append({"kind": "skip", "source": s, "target": t,
                               "weight": w, "components": len(adj) - len(result)})
            continue
        if size[a] < size[b]:
            a, b = b, a
        parent[b] = a
        size[a] += size[b]
        result.append((s, t, w))
        if events is not None:
            events.append({"kind": "accept", "source": s, "target": t,
                           "weight": w, "components": len(adj) - len(result)})
    return {"edges": result, "weight": math.fsum(w for _, _, w in result),
            "components": len(adj) - len(result)}, root


def maximum_flow(graph, source, sink, *, predicates=None, capacities):
    """Edmonds-Karp directed integral max flow and residual min-cut partition.

    Each selected triple needs a nonnegative integer capacity. Parallel
    predicates add capacities, including antiparallel edges. Self-loops are ignored.
    """
    residual = {node: {} for node in graph.nodes}
    _require_node(residual, source)
    _require_node(residual, sink)
    if source == sink:
        raise ValueError("source and sink must differ")
    for s, p, t in _edges(graph, predicates):
        if (s, p, t) not in capacities:
            raise ValueError("missing edge capacity")
        cap = capacities[s, p, t]
        _integer(cap, "capacity", 0)
        if s == t:
            continue
        residual[s][t] = residual[s].get(t, 0) + cap
        residual[t].setdefault(s, 0)
    value = 0
    while True:
        parent = {source: None}
        queue = deque([source])
        while queue and sink not in parent:
            node = queue.popleft()
            for other, cap in residual[node].items():
                if cap > 0 and other not in parent:
                    parent[other] = node
                    queue.append(other)
        if sink not in parent:
            break
        node, path = sink, []
        while node != source:
            previous = parent[node]
            path.append((previous, node))
            node = previous
        amount = min(residual[s][t] for s, t in path)
        for s, t in path:
            residual[s][t] -= amount
            residual[t][s] += amount
        value += amount
    return {"value": value, "source_side": [node for node in residual if node in parent],
            "sink_side": [node for node in residual if node not in parent]}


def global_minimum_cut(graph, *, predicates=None, capacities=None, directed=True):
    """Exact global nontrivial edge cut via existing maximum_flow.

    With unit capacities each selected triple counts once. In undirected mode
    each triple represents an undirected edge: reciprocal and distinct predicate
    triples add capacity. Loops cannot cross a cut. At least two nodes required.
    Return value and both partitions, including isolates. Test both orientations
    of a fixed pivot in the directed case; any nontrivial partition separates
    that pivot from another vertex. Intended for small reference graphs.
    """
    if type(directed) is not bool or len(graph.nodes) < 2:
        raise ValueError("expected directed bool and at least two nodes")
    edges = _edges(graph, predicates)
    caps = {}
    from onto import Graph
    projection = Graph()
    for node in graph.nodes:
        projection.add(node, graph.nodes[node]["type"])
    for s, p, t in edges:
        edge = (s, p, t)
        if capacities is not None and edge not in capacities:
            raise ValueError("missing edge capacity")
        cap = 1 if capacities is None else capacities[edge]
        _integer(cap, "capacity", 0)
        if s == t:
            continue
        for u, v in ((s, t),) if directed else ((s, t), (t, s)):
            key = (u, "cut", v)
            projection.link(*key)
            caps[key] = caps.get(key, 0) + cap
    pivot, *others = graph.nodes
    best = None
    for other in others:
        pairs = ((pivot, other), (other, pivot)) if directed else ((pivot, other),)
        for source, sink in pairs:
            result = maximum_flow(projection, source, sink, capacities=caps)
            if best is None or result["value"] < best["value"]:
                best = result
            if best["value"] == 0:
                return best
    return best


def _restore_path(predecessor, start, goal):
    if start == goal:
        return [start]
    if predecessor.get(goal) is None:
        return None
    path = [goal]
    while path[-1] != start:
        path.append(predecessor[path[-1]])
    return list(reversed(path))


def a_star(graph, start, goal, *, heuristic, predicates=None, direction="out", weights=None):
    """Exact A* with an explicitly supplied consistent, nonnegative heuristic.

    heuristic maps every projected node to a finite estimate; h(goal)=0.
    Consistency is checked on all projected edges, including unreachable ones.
    A missing path yields {"path": None, "distance": None}.
    """
    adj, h = _a_star_projection(graph, start, goal, heuristic, predicates, direction, weights)
    return _a_star(adj, start, goal, h)


def a_star_trace(graph, start, goal, *, heuristic, predicates=None, direction="out", weights=None):
    """Replay exact A* with the same checked projection, heuristic and solver.

    The weighted arcs retain insertion order. Each real queue pop is settle
    (current best cost) or stale (superseded entry); priority is the popped
    g + h. The search stops immediately when goal settles. Relax events use
    the Dijkstra trace contract: only improved=True changes the replayed
    distance/predecessor. Unreached vertices have no tentative distance.
    Result is exactly a_star's ordinary path and distance, or two Nones.
    """
    adj, h = _a_star_projection(graph, start, goal, heuristic, predicates, direction, weights)
    events = []
    result = _a_star(adj, start, goal, h, events=events)
    return {"start": start, "goal": goal, "nodes": list(adj),
            "edges": [{"source": node, "target": other, "weight": weight}
                      for node, neighbors in adj.items() for other, weight in neighbors.items()],
            "heuristic": h, "events": events, "result": result}


def _a_star_projection(graph, start, goal, heuristic, predicates, direction, weights):
    adj = _adjacency(graph, predicates, direction, weights, nonnegative=True)
    _require_node(adj, start)
    _require_node(adj, goal)
    if set(heuristic) != set(adj):
        raise ValueError("heuristic must cover exactly the projected vertices")
    h = {node: _number(heuristic[node]) for node in adj}
    if h[goal] != 0 or any(v < 0 for v in h.values()):
        raise ValueError("heuristic must be nonnegative and zero at goal")
    if any(h[s] > _add(w, h[t]) for s in adj for t, w in adj[s].items()):
        raise ValueError("inconsistent heuristic")
    return adj, h


def _a_star(adj, start, goal, h, *, events=None):
    seq = count()
    dist, parent = {start: 0.0}, {}
    queue = [(h[start], next(seq), 0.0, start)]
    while queue:
        priority, _, cost, node = heapq.heappop(queue)
        if cost != dist[node]:
            if events is not None:
                events.append({"kind": "stale", "node": node, "cost": cost, "priority": priority})
            continue
        if events is not None:
            events.append({"kind": "settle", "node": node, "cost": cost, "priority": priority})
        if node == goal:
            return {"path": _restore_path(parent, start, goal), "distance": cost}
        for other, weight in adj[node].items():
            candidate = _add(cost, weight)
            previous = dist.get(other, math.inf)
            improved = candidate < previous
            if events is not None:
                events.append({"kind": "relax", "source": node, "target": other,
                               "weight": weight, "candidate": candidate,
                               "previous": None if previous == math.inf else previous,
                               "improved": improved})
            if improved:
                dist[other], parent[other] = candidate, node
                heapq.heappush(queue, (_add(candidate, h[other]), next(seq), candidate, other))
    return {"path": None, "distance": None}


def yen_shortest_paths(graph, start, goal, k, *, predicates=None, direction="out", weights=None):
    """Yen's k shortest loopless paths in a simple nonnegative-cost projection.

    Equal-cost paths use deterministic insertion order, not lexicographic ID order.
    Returns at most k distinct vertex paths, empty when goal is unreachable.
    """
    _integer(k, "k", 1)
    adj = _adjacency(graph, predicates, direction, weights, nonnegative=True)
    _require_node(adj, start)
    _require_node(adj, goal)
    initial = _dijkstra(adj, start)
    if initial["distance"][goal] is None:
        return []
    first = tuple(_restore_path(initial["predecessor"], start, goal))
    accepted = [(initial["distance"][goal], first)]
    generated, candidates, seq = {first}, [], count()
    while len(accepted) < k:
        _, last = accepted[-1]
        prefix_cost = 0.0
        for i in range(len(last) - 1):
            root, spur = last[:i+1], last[i]
            excluded = set(root[:-1])
            blocked = {path[i+1] for _, path in accepted
                       if len(path) > i+1 and path[:i+1] == root}
            projection = {
                s: {t: w for t, w in adj[s].items()
                    if t not in excluded and not (s == spur and t in blocked)}
                for s in adj if s not in excluded
            }
            tail = _dijkstra(projection, spur)
            if tail["distance"][goal] is not None:
                path = root[:-1] + tuple(_restore_path(tail["predecessor"], spur, goal))
                if path not in generated:
                    generated.add(path)
                    heapq.heappush(candidates, (_add(prefix_cost, tail["distance"][goal]),
                                                next(seq), path))
            prefix_cost = _add(prefix_cost, adj[spur][last[i+1]])
        if not candidates:
            break
        cost, _, path = heapq.heappop(candidates)
        accepted.append((cost, path))
    return [{"path": list(path), "distance": cost} for cost, path in accepted]


def _l2(values):
    norm = math.hypot(*values.values())
    return {n: v / norm if norm else 0.0 for n, v in values.items()}


def _iteration_parameters(tolerance, max_iterations):
    tolerance = _number(tolerance)
    _integer(max_iterations, "max_iterations", 1)
    if tolerance <= 0:
        raise ValueError("tolerance must be positive")
    return tolerance


def hits(graph, *, predicates=None, tolerance=1e-10, max_iterations=200):
    """Unweighted directed HITS; L2-normalized hubs and authorities.

    Empty or edgeless graphs have zero scores. Reports convergence explicitly.
    """
    tolerance = _iteration_parameters(tolerance, max_iterations)
    adj = _adjacency(graph, predicates, "out")
    hubs = _l2(dict.fromkeys(adj, 1.0))
    authority = hubs.copy()
    for iteration in range(1, max_iterations + 1):
        raw = dict.fromkeys(adj, 0.0)
        for s, neighbors in adj.items():
            for t in neighbors:
                raw[t] += hubs[s]
        a = _l2(raw)
        h = _l2({s: math.fsum(a[t] for t in neighbors) for s, neighbors in adj.items()})
        residual = max((abs(a[n] - authority[n]) + abs(h[n] - hubs[n]) for n in adj), default=0.0)
        hubs, authority = h, a
        if residual <= tolerance:
            break
    return {"hubs": hubs, "authorities": authority, "iterations": iteration,
            "residual": residual, "converged": residual <= tolerance}


def eigenvector_centrality(graph, *, predicates=None, direction="out",
                           tolerance=1e-10, max_iterations=200):
    """Incoming eigenvector centrality by shifted (A+I) power iteration.

    direction specifies the projection; nonunique principal eigenspaces are
    possible. Edgeless graphs return zero rather than assert a unique ranking.
    Convergence is based on the iterate residual, not a spectral certificate.
    """
    tolerance = _iteration_parameters(tolerance, max_iterations)
    adj = _adjacency(graph, predicates, direction)
    if not any(adj.values()):
        return {"scores": dict.fromkeys(adj, 0.0), "iterations": 0,
                "residual": 0.0, "converged": True}
    scores = _l2(dict.fromkeys(adj, 1.0))
    for iteration in range(1, max_iterations + 1):
        updated = scores.copy()
        for s, neighbors in adj.items():
            for t in neighbors:
                updated[t] += scores[s]
        updated = _l2(updated)
        residual = math.fsum(abs(updated[n] - scores[n]) for n in adj)
        scores = updated
        if residual <= tolerance:
            break
    return {"scores": scores, "iterations": iteration, "residual": residual,
            "converged": residual <= tolerance}


def clique_count(graph, k, *, predicates=None):
    """Exact count of size-k cliques in the simple undirected projection.

    Includes per-node participation; exponential worst case, for small inputs.
    Sizes 1–3 use direct counts and the shared triangle calculation.
    Larger sizes use ordered candidate intersections and no recursion.
    """
    _integer(k, "k", 1)
    if k == 3:
        return triangle_count(graph, predicates=predicates)
    adj = _simple(graph, predicates)
    if k == 1:
        return {"total": len(adj), "per_node": dict.fromkeys(adj, 1)}
    if k == 2:
        per_node = {node: len(neighbors) for node, neighbors in adj.items()}
        return {"total": sum(per_node.values()) // 2, "per_node": per_node}
    per_node = dict.fromkeys(adj, 0)
    if k > len(adj):
        return {"total": 0, "per_node": per_node}
    total = 0
    order = {node: i for i, node in enumerate(adj)}
    stack = [((), tuple(adj))]
    while stack:
        chosen, candidates = stack.pop()
        needed = k - len(chosen)
        if needed == 0:
            total += 1
            for node in chosen:
                per_node[node] += 1
            continue
        if len(candidates) < needed:
            continue
        for i, node in enumerate(candidates[:len(candidates)-needed+1]):
            later = tuple(other for other in candidates[i+1:]
                          if other in adj[node] and order[other] > order[node])
            stack.append((chosen + (node,), later))
    return {"total": total, "per_node": per_node}


def _katz_step(adj, mass, attenuation):
    result = {}
    for s, value in mass.items():
        for t in adj[s]:
            result[t] = _add(result.get(t, 0.0), attenuation * value)
    return result


def katz_walk_score(graph, left, right, *, max_length, attenuation=0.1,
                    predicates=None, direction="out"):
    """Finite-length Katz link score: sum alpha**length times number of walks.

    This is a truncated walk sum, not the infinite Katz series or probability.
    Repeated vertices and cycles are permitted; the zero-length walk is excluded.
    """
    _integer(max_length, "max_length", 1)
    attenuation = _number(attenuation)
    if not 0 < attenuation < 1:
        raise ValueError("attenuation must be between zero and one")
    adj = _adjacency(graph, predicates, direction)
    _require_node(adj, left)
    _require_node(adj, right)
    mass = {left: 1.0}
    terms = []
    for _ in range(max_length):
        mass = _katz_step(adj, mass, attenuation)
        terms.append(mass.get(right, 0.0))
        if not mass:
            break
    return math.fsum(terms)


def _partition(adj, labels):
    if set(labels) != set(adj):
        raise ValueError("community labels must cover exactly the projected vertices")
    if any(not isinstance(label, (str, int)) or isinstance(label, bool)
           for label in labels.values()):
        raise ValueError("community labels must be strings or integers")


def _modularity(adj, labels):
    total = math.fsum(w for neighbors in adj.values() for w in neighbors.values())
    if not total:
        return None
    internal, volume = Counter(), Counter()
    for s, neighbors in adj.items():
        label = labels[s]
        for t, weight in neighbors.items():
            volume[label] += weight
            if labels[t] == label:
                internal[label] += weight
    return math.fsum(internal[c] / total - (v / total) ** 2 for c, v in volume.items())


def modularity(graph, labels, *, predicates=None):
    """Newman-Girvan modularity (resolution=1, undirected simple projection)."""
    adj = _simple(graph, predicates)
    _partition(adj, labels)
    return _modularity(adj, labels)


def conductance(graph, nodes, *, predicates=None):
    """Cut size divided by the smaller side's volume; zero volume yields None."""
    adj = _simple(graph, predicates)
    if isinstance(nodes, (str, bytes)):
        raise ValueError("nodes must be a collection")
    side = set(nodes)
    if not side <= adj.keys():
        raise ValueError("unknown cut node")
    left = sum(len(adj[n]) for n in side)
    right = sum(len(adj[n]) for n in adj if n not in side)
    if not min(left, right):
        return None
    cut = sum(t not in side for s in side for t in adj[s])
    return cut / min(left, right)


def louvain(graph, *, predicates=None, tolerance=1e-12, max_passes=50, max_levels=20):
    """Deterministic, multilevel Louvain modularity heuristic for small graphs.

    Start with singleton communities; greedily move vertices to neighboring
    communities or a singleton if modularity increases, then contract communities.
    Original loops/parallel edges follow the undirected simple projection.
    Contracted internal edges are retained as double-counted diagonal weights.
    Recomputes objective for candidate moves; deliberately not scalable GDS code.
    """
    tolerance = _iteration_parameters(tolerance, max_passes)
    _integer(max_levels, "max_levels", 1)
    original = _simple(graph, predicates)
    original_labels = {n: n for n in original}
    if not any(original.values()):
        return {"labels": original_labels, "modularity": None, "levels": 0,
                "passes": 0, "converged": True}
    adj = original
    members = {n: [n] for n in adj}
    total_passes = 0
    converged = False
    for level in range(1, max_levels + 1):
        labels = {n: i for i, n in enumerate(adj)}
        value = _modularity(adj, labels)
        stable = False
        for _ in range(max_passes):
            total_passes += 1
            changed = False
            for n in adj:
                old = labels[n]
                options = list(dict.fromkeys(labels[t] for t in adj[n] if t != n))
                if sum(label == old for label in labels.values()) > 1:
                    options.append(max(labels.values()) + 1)
                best, best_value = old, value
                for candidate in options:
                    if candidate == old:
                        continue
                    labels[n] = candidate
                    trial = _modularity(adj, labels)
                    if trial > best_value + tolerance:
                        best, best_value = candidate, trial
                labels[n] = best
                if best != old:
                    value, changed = best_value, True
            if not changed:
                stable = True
                break
        groups = {}
        for n in adj:
            groups.setdefault(labels[n], []).extend(members[n])
        original_labels = {n: group[0] for group in groups.values() for n in group}
        if not stable:
            break
        if len(groups) == len(adj) or len(groups) == 1:
            converged = True
            break
        merged = {label: {} for label in groups}
        for s, neighbors in adj.items():
            a = labels[s]
            for t, weight in neighbors.items():
                c = labels[t]
                merged[a][c] = merged[a].get(c, 0.0) + weight
        adj, members = merged, groups
    return {"labels": {n: original_labels[n] for n in original},
            "modularity": _modularity(original, original_labels), "levels": level,
            "passes": total_passes, "converged": converged}


def simrank(graph, *, predicates=None, direction="in", decay=0.8,
            tolerance=1e-8, max_iterations=100):
    """Pairwise unweighted SimRank, using synchronous neighbor-pair updates.

    Diagonal is one; different nodes with an empty neighbor set score zero.
    O(V^2) storage, dense reference computation, not a sparse approximation.
    """
    decay = _number(decay)
    if not 0 <= decay < 1:
        raise ValueError("decay must be in [0, 1)")
    tolerance = _iteration_parameters(tolerance, max_iterations)
    adj = _adjacency(graph, predicates, direction)
    nodes = tuple(adj)
    scores = {a: {b: float(a == b) for b in nodes} for a in nodes}
    for iteration in range(1, max_iterations + 1):
        updated = {a: {a: 1.0} for a in nodes}
        residual = 0.0
        for i, a in enumerate(nodes):
            for b in nodes[i+1:]:
                if adj[a] and adj[b]:
                    value = decay * math.fsum(scores[s][t] for s in adj[a] for t in adj[b])
                    value /= len(adj[a]) * len(adj[b])
                else:
                    value = 0.0
                updated[a][b] = updated[b][a] = value
                residual = max(residual, abs(value - scores[a][b]))
        scores = updated
        if residual <= tolerance:
            break
    return {"scores": {a: {b: scores[a][b] for b in nodes} for a in nodes},
            "iterations": iteration, "residual": residual,
            "converged": residual <= tolerance}


def filtered_node_similarity(graph, sources, targets, *, predicates=None,
                             direction="out", metric="jaccard", k=10, floor=0.0):
    """Exact top-k binary-neighborhood matches restricted to declared IDs.

    Excludes self pairs and undefined scores; ties preserve target order.
    Existing node_similarity scoring is shared, not repeated.
    """
    _integer(k, "k", 1)
    floor = _number(floor)
    if not 0 <= floor <= 1 or metric not in ("jaccard", "overlap", "cosine"):
        raise ValueError("invalid similarity floor or metric")
    if isinstance(sources, (str, bytes)) or isinstance(targets, (str, bytes)):
        raise ValueError("sources and targets must be collections of IDs")
    adj = _adjacency(graph, predicates, direction)
    sources, targets = list(dict.fromkeys(sources)), list(dict.fromkeys(targets))
    for node in sources + targets:
        _require_node(adj, node)
    result = {}
    for s in sources:
        scores = ((t, _node_similarity(adj, s, t)[metric]) for t in targets if s != t)
        matches = ({"node": t, "score": score} for t, score in scores
                   if score is not None and score >= floor)
        # For small k, retain only the best k matches; nlargest is stable on ties.
        # Keep the full sort for broad requests where heap maintenance costs more.
        if k * 8 <= len(targets):
            result[s] = heapq.nlargest(k, matches, key=lambda row: row["score"])
        else:
            result[s] = sorted(matches, key=lambda row: -row["score"])[:k]
    return result


def minimum_cost_maximum_flow(graph, source, sink, *, capacities, costs, predicates=None):
    """Exact integral max flow of minimum cost, using successive shortest paths.

    Each selected directed triple needs nonnegative integer capacity and cost.
    Distinct parallel/antiparallel edges retain individual residual arcs.
    Negative input costs are outside this reference implementation's contract;
    negative residual reverse costs are required and handled by Bellman-Ford.
    Self loops are ignored; outputs include their zero flow. No capacity scaling.
    """
    edges = _edges(graph, predicates)
    adj = {node: [] for node in graph.nodes}
    _require_node(adj, source)
    _require_node(adj, sink)
    if source == sink:
        raise ValueError("source and sink must differ")
    refs = {}
    for s, p, t in edges:
        edge = s, p, t
        if edge not in capacities or edge not in costs:
            raise ValueError("missing capacity or cost")
        cap, cost = capacities[edge], costs[edge]
        _integer(cap, "capacity", 0)
        _integer(cost, "cost", 0)
        if s != t:
            refs[edge] = len(adj[s])
            adj[s].append([t, len(adj[t]), cap, cost])
            adj[t].append([s, len(adj[s])-1, 0, -cost])
    value = 0
    while True:
        dist, parent = {source: 0}, {}
        for _ in range(len(adj)-1):
            changed = False
            for s, arcs in adj.items():
                if s not in dist:
                    continue
                for index, (t, _, cap, cost) in enumerate(arcs):
                    if cap and (t not in dist or dist[s] + cost < dist[t]):
                        dist[t], parent[t] = dist[s] + cost, (s, index)
                        changed = True
            if not changed:
                break
        if sink not in dist:
            break
        node, path = sink, []
        while node != source:
            s, i = parent[node]
            path.append((s, i))
            node = s
        amount = min(adj[s][i][2] for s, i in path)
        for s, i in path:
            t, reverse, _, _ = adj[s][i]
            adj[s][i][2] -= amount
            adj[t][reverse][2] += amount
        value += amount
    flows = []
    total_cost = 0
    for s, p, t in edges:
        edge = s, p, t
        flow = capacities[edge] - adj[s][refs[edge]][2] if edge in refs else 0
        flows.append({"source": s, "predicate": p, "target": t, "flow": flow})
        total_cost += flow * costs[edge]
    return {"value": value, "cost": total_cost, "flows": flows}


def delta_stepping(graph, start, *, delta=1.0, predicates=None, direction="out", weights=None):
    """Single-threaded Delta-Stepping, light-edge closure then heavy-edge relaxation.

    Nonnegative finite weights and positive finite bucket width. As for Dijkstra,
    parallel relations collapse to minimum cost; ties need not choose the same
    predecessor. No concurrency or bucket-fusion optimization is claimed.
    """
    delta = _number(delta)
    if delta <= 0:
        raise ValueError("delta must be positive")
    adj = _adjacency(graph, predicates, direction, weights, nonnegative=True)
    _require_node(adj, start)
    dist, parent = {start: 0.0}, {}
    buckets, pending = {0: {start: None}}, [0]
    delta_num, delta_den = delta.as_integer_ratio()

    def bucket(distance):
        numerator, denominator = distance.as_integer_ratio()
        return numerator * delta_den // (denominator * delta_num)

    def relax(s, t, weight):
        candidate = _add(dist[s], weight)
        if t in dist and candidate >= dist[t]:
            return
        if t in dist:
            buckets.get(bucket(dist[t]), {}).pop(t, None)
        dist[t], parent[t] = candidate, s
        index = bucket(candidate)
        if not buckets.get(index):
            buckets[index] = {}
            heapq.heappush(pending, index)
        buckets[index][t] = None

    while pending:
        index = heapq.heappop(pending)
        settled = {}
        while buckets.get(index):
            frontier = tuple(buckets.pop(index))
            for s in frontier:
                if bucket(dist[s]) != index:
                    continue
                settled[s] = None
                for t, weight in adj[s].items():
                    if weight <= delta:
                        relax(s, t, weight)
        for s in settled:
            for t, weight in adj[s].items():
                if weight > delta:
                    relax(s, t, weight)
    return _path_result(adj, dist, parent)


def article_rank(graph, *, predicates=None, direction="out", damping=0.85,
                 tolerance=1e-10, max_iterations=200):
    """Unweighted ArticleRank with average out-degree in the denominator.

    Recurrence r(v)=(1-d)+d*sum(r(u)/(out_degree(u)+mean_out_degree)).
    No dangling redistribution or output normalization; these are influence
    scores, not probabilities. Reports L1 iterate residual and convergence.
    """
    tolerance = _iteration_parameters(tolerance, max_iterations)
    damping = _number(damping)
    if not 0 <= damping < 1:
        raise ValueError("damping must be in [0, 1)")
    adj = _adjacency(graph, predicates, direction)
    if not adj:
        return {"scores": {}, "iterations": 0, "residual": 0.0, "converged": True}
    average = sum(map(len, adj.values())) / len(adj)
    scores = dict.fromkeys(adj, 1.0)
    for iteration in range(1, max_iterations + 1):
        updated = dict.fromkeys(adj, 1 - damping)
        for s, neighbors in adj.items():
            if neighbors:
                share = damping * scores[s] / (len(neighbors) + average)
                for t in neighbors:
                    updated[t] += share
        residual = math.fsum(abs(updated[n] - scores[n]) for n in adj)
        scores = updated
        if residual <= tolerance:
            break
    return {"scores": scores, "iterations": iteration,
            "residual": residual, "converged": residual <= tolerance}


def _low_links(graph, predicates, *, blocks=False):
    return undirected_low_links(_simple(graph, predicates), blocks=blocks)


def collapse_reciprocal(graph, directions, *, predicates=None):
    """Retained selected triples after declared symmetric relations are folded."""
    edges = _edges(graph, predicates)
    return [edges[index] for index in edge_collapse_reciprocal(edges, directions)]


def transitivity_witness(graph, *, predicates=None):
    """Two selected triples whose distinct-endpoint chord is absent, or None."""
    edges = _edges(graph, predicates)
    indices = edge_transitivity_witness(edges)
    return None if indices is None else [edges[index] for index in indices]


def cycle_basis(graph, *, predicates=None):
    """Fundamental basis of selected Graph triples, in projected edge order."""
    edges = _edges(graph, predicates)
    result = edge_cycle_basis(edges)
    result["cycles"] = [[edges[index] for index in cycle] for cycle in result["cycles"]]
    return result


def directed_cycle(graph, *, predicates=None):
    """Shortest directed cycle of selected triples, or None."""
    edges = _edges(graph, predicates)
    indices = edge_directed_cycle(edges)
    return None if indices is None else [edges[index] for index in indices]


def immediate_dominators(graph, roots, *, predicates=None, direction="out"):
    """Multi-entry dominance over selected Graph triples; unreachable separate."""
    if direction not in ("out", "in"):
        raise ValueError("direction must be out or in")
    edges = _edges(graph, predicates)
    if isinstance(roots, (str, bytes)):
        raise ValueError("roots must be a collection of IDs")
    roots = list(roots)
    for root in roots:
        _require_node(graph.nodes, root)
    if direction == "in":
        edges = [(t, p, s) for s, p, t in edges]
    return edge_dominators(edges, roots, nodes=graph.nodes)


def bridges(graph, *, predicates=None):
    """All bridges of the simple undirected projection, using iterative low links.

    Reciprocal/parallel relationships are collapsed; self-loops do not count.
    A projected bridge is not necessarily a bridge of the original multigraph.
    """
    return _low_links(graph, predicates)["bridges"]


def articulation_points(graph, *, predicates=None):
    """Vertices whose removal increases the number of undirected components."""
    return _low_links(graph, predicates)["articulation_points"]


def biconnected_components(graph, *, predicates=None):
    """Undirected vertex blocks: articulation vertices may occur in several.

    Each bridge forms a two-vertex block; isolated vertices form singleton
    blocks. Parallel edges and loops follow the same simple projection as
    bridges and articulation_points. No recursive DFS stack is required.
    """
    return _low_links(graph, predicates, blocks=True)["biconnected_components"]


def speaker_listener_label_propagation(graph, *, predicates=None, iterations=30,
                                       min_association=0.2, seed=0):
    """Seeded SLPA with asynchronous listener updates and frequency threshold.

    Each speaker draws a label from its memory proportional to frequency;
    the listener records a most-voted label (random ties). Retains overlapping
    label memberships; no claim of unique or optimal communities.
    """
    _integer(iterations, "iterations", 0)
    threshold = _number(min_association)
    if not 0 < threshold <= 1:
        raise ValueError("min_association must be in (0, 1]")
    adj = _simple(graph, predicates)
    rng = random.Random(seed)
    memory = {node: Counter({node: 1}) for node in adj}
    listeners = list(adj)
    for _ in range(iterations):
        rng.shuffle(listeners)
        for node in listeners:
            votes = Counter()
            for speaker in adj[node]:
                bag = memory[speaker]
                label = rng.choices(tuple(bag), weights=tuple(bag.values()), k=1)[0]
                votes[label] += 1
            if votes:
                largest = max(votes.values())
                chosen = rng.choice([label for label, n in votes.items() if n == largest])
                memory[node][chosen] += 1
    return {node: {label: amount / memory[node].total()
                   for label, amount in memory[node].items()
                   if amount / memory[node].total() >= threshold}
            for node in adj}


def maximum_k_cut(graph, k, *, predicates=None, max_passes=100):
    """Deterministic unweighted approximate maximum k-cut by local improvement.

    At most k nonempty parts, initialized round-robin. Every move increases
    the cut by at least one edge; stable means no improving one-node move.
    """
    _integer(k, "k", 1)
    _integer(max_passes, "max_passes", 1)
    adj = _simple(graph, predicates)
    if not adj:
        return {"labels": {}, "cut": 0, "edges": 0, "passes": 0, "converged": True}
    k = min(k, len(adj))
    labels = {n: i % k for i, n in enumerate(adj)}
    for iteration in range(1, max_passes + 1):
        changed = False
        for node, neighbors in adj.items():
            counts = Counter(labels[t] for t in neighbors)
            old = labels[node]
            best = min(range(k), key=lambda label: counts[label])
            if counts[best] < counts[old]:
                labels[node], changed = best, True
        if not changed:
            break
    cut = sum(labels[s] != labels[t] for s in adj for t in adj[s]) // 2
    return {"labels": labels, "cut": cut, "edges": sum(map(len, adj.values())) // 2,
            "passes": iteration, "converged": not changed}


def k_spanning_tree(graph, source, k, *, predicates=None, weights=None):
    """Heuristic minimum-weight k-vertex tree from the source's weak component.

    Reuse Kruskal's forest; prune highest-weight leaf edges until k vertices
    remain. The source itself need not remain. A smaller component is returned
    with complete=False. Does not certify the globally minimum k-tree.
    """
    _integer(k, "k", 1)
    if isinstance(predicates, (str, bytes)):
        raise ValueError("predicates must be a collection")
    adj = _adjacency(graph, predicates, "both", weights)
    _require_node(adj, source)
    forest, root = _minimum_spanning_forest(adj)
    representative = root(source)
    component = {node for node in adj if root(node) == representative}
    edges = [(s, t, w) for s, t, w in forest["edges"] if s in component]
    degrees = Counter(n for s, t, _ in edges for n in (s, t))
    while len(component) > k:
        index = max((i for i, (s, t, _) in enumerate(edges)
                     if degrees[s] == 1 or degrees[t] == 1),
                    key=lambda i: edges[i][2])
        s, t, _ = edges.pop(index)
        removed = s if degrees[s] == 1 else t
        component.remove(removed)
        degrees[s] -= 1
        degrees[t] -= 1
    return {"nodes": [n for n in adj if n in component], "edges": edges,
            "weight": math.fsum(w for _, _, w in edges), "complete": len(component) == k}


def _tree_candidates(edges, *, max_edges):
    """Bounded exact edge-subset search, never silently truncates."""
    if len(edges) > max_edges:
        raise ValueError(f"exact tree search limited to {max_edges} projected edges")
    for size in range(len(edges) + 1):
        yield from combinations(edges, size)


def directed_steiner_tree(graph, root, terminals, *, predicates=None, weights=None):
    """Exact small directed Steiner tree, at most 18 projected nonloop edges.

    Nonnegative finite costs. Searches edge subsets for a root-reachable tree
    spanning all requested terminals, breaking cost ties by fewer edges.
    Unreachable terminals return None; no graph mutation or inferred relation.
    """
    adj = _adjacency(graph, predicates, "out", weights, nonnegative=True)
    _require_node(adj, root)
    if isinstance(terminals, (str, bytes)):
        raise ValueError("terminals must be a collection")
    required = set(terminals)
    if not required <= adj.keys():
        raise ValueError("unknown terminal")
    if required <= {root}:
        return {"nodes": [root], "edges": [], "weight": 0.0}
    reachable = set(_unweighted(adj, root)[0])
    if not required <= reachable:
        return None
    edges = [(s, t, w) for s in adj for t, w in adj[s].items() if s != t and s in reachable]
    best, best_key = None, None
    for candidate in _tree_candidates(edges, max_edges=18):
        weight = math.fsum(w for _, _, w in candidate)
        key = weight, len(candidate)
        if best_key is not None and key >= best_key:
            continue
        projection = {root: {}}
        for s, t, w in candidate:
            projection.setdefault(s, {})[t] = w
            projection.setdefault(t, {})
        if len(candidate) != len(projection) - 1:
            continue
        visited = set(_unweighted(projection, root)[0])
        if visited == projection.keys() and required <= visited:
            best, best_key = (visited, candidate), key
    if best is None:
        return None
    visited, selected = best
    return {"nodes": [n for n in adj if n in visited], "edges": list(selected),
            "weight": best_key[0]}


def prize_collecting_steiner_tree(graph, *, prizes, predicates=None, weights=None):
    """Exact small undirected prize-collecting Steiner tree (nonempty).

    Minimize selected edge costs plus uncollected vertex prizes. All costs and
    prizes must be finite and nonnegative. Considers singletons, trees only,
    and at most 18 projected nonloop edges. No approximation guarantee is used.
    """
    adj = _adjacency(graph, predicates, "both", weights, nonnegative=True)
    if set(prizes) != set(adj):
        raise ValueError("prizes must cover exactly the projected vertices")
    prizes = {n: _number(p) for n, p in prizes.items()}
    if any(p < 0 for p in prizes.values()):
        raise ValueError("prizes must be nonnegative")
    if not adj:
        return None
    order = {n: i for i, n in enumerate(adj)}
    edges = [(s, t, w) for s in adj for t, w in adj[s].items() if order[s] < order[t]]
    if len(edges) > 18:
        raise ValueError("exact tree search limited to 18 projected edges")
    total = math.fsum(prizes.values())
    singleton = max(adj, key=prizes.__getitem__)
    best_nodes, best_edges = {singleton}, ()
    best_key = (math.fsum(p for n, p in prizes.items() if n != singleton), 0)
    for candidate in _tree_candidates(edges, max_edges=18):
        if not candidate:
            continue
        projection = {}
        weight = math.fsum(w for _, _, w in candidate)
        for s, t, w in candidate:
            projection.setdefault(s, {})[t] = w
            projection.setdefault(t, {})[s] = w
        if len(candidate) != len(projection) - 1:
            continue
        missed = math.fsum(p for n, p in prizes.items() if n not in projection)
        key = (_add(weight, missed), len(candidate))
        if key >= best_key:
            continue
        visited = set(_unweighted(projection, next(iter(projection)))[0])
        if visited == projection.keys():
            best_nodes, best_edges, best_key = visited, candidate, key
    collected = math.fsum(prizes[n] for n in best_nodes)
    return {"nodes": [n for n in adj if n in best_nodes], "edges": list(best_edges),
            "weight": math.fsum(w for _, _, w in best_edges),
            "collected_prize": collected, "uncollected_prize": math.fsum(
                p for n, p in prizes.items() if n not in best_nodes),
            "objective": best_key[0], "total_prize": total}


def celf(graph, k, *, predicates=None, probability=0.1, simulations=100, seed=0):
    """CELF influence maximization on fixed independent-cascade live-edge samples.

    The sample-average reachability objective is monotone submodular, so stale
    marginal gains are valid upper bounds. Lazy greedy selection is exact for
    that greedy sample objective, not for the global stochastic optimum.
    """
    _integer(k, "k", 0)
    _integer(simulations, "simulations", 1)
    probability = _number(probability)
    if not 0 <= probability <= 1:
        raise ValueError("probability must be in [0, 1]")
    adj = _adjacency(graph, predicates, "out")
    if k > len(adj):
        raise ValueError("k exceeds number of nodes")
    if not k:
        return {"seeds": [], "estimated_spread": 0.0, "simulations": simulations,
                "gain_evaluations": 0}
    rng = random.Random(seed)
    samples = [{s: {t: w for t, w in adj[s].items() if rng.random() < probability}
                for s in adj} for _ in range(simulations)]
    covered = [set() for _ in samples]
    evaluations = 0

    def reach(node):
        return [set(_unweighted(sample, node)[0]) for sample in samples]

    def gain(reachable):
        nonlocal evaluations
        evaluations += 1
        return sum(len(row - already) for row, already in zip(reachable, covered))

    queue = [(-gain(reach(node)), i, 0, node) for i, node in enumerate(adj)]
    heapq.heapify(queue)
    selected = []
    while len(selected) < k:
        negative, order, epoch, node = heapq.heappop(queue)
        reachable = reach(node)
        if epoch != len(selected):
            heapq.heappush(queue, (-gain(reachable), order, len(selected), node))
            continue
        selected.append({"node": node, "marginal_spread": -negative / simulations})
        for row, already in zip(reachable, covered):
            already.update(row)
    return {"seeds": selected, "estimated_spread": sum(map(len, covered)) / simulations,
            "simulations": simulations, "gain_evaluations": evaluations}


def _relation_pairs(graph, predicates):
    pairs = {}
    for s, p, t in _edges(graph, predicates):
        pairs.setdefault((s, t), set()).add(p)
    return pairs


def subgraph_isomorphism(pattern, target, *, predicates=None, induced=True,
                         match_types=True, max_states=100000):
    """Exact typed directed subgraph match, returning one injective mapping or None.

    Tests relation labels (including parallel predicates and self-loops) and,
    by default, node types. Induced matching forbids extra selected edges
    between mapped vertices; noninduced matching allows them. Node IDs and
    other properties are not compared. Bounded feasibility backtracking;
    raises on exhausted search budget instead of reporting a false nonmatch.
    Not claimed to implement all VF2 pruning rules.
    """
    return _match_graphs(pattern, target, predicates=predicates, induced=induced,
                         match_types=match_types, max_states=max_states, full=False)


def _match_graphs(pattern, target, *, predicates, induced, match_types, max_states, full):
    _integer(max_states, "max_states", 1)
    if not isinstance(induced, bool) or not isinstance(match_types, bool):
        raise ValueError("matching flags must be bool")
    selected = _predicate_selection(predicates)
    left, right = _relation_pairs(pattern, selected), _relation_pairs(target, selected)
    if len(pattern.nodes) > len(target.nodes) or (full and len(pattern.nodes) != len(target.nodes)):
        return None
    if not pattern.nodes:
        return {}
    # A full bijection preserves the total number of selected labelled edges.
    # Reject this necessary invariant before consuming the search-state budget.
    if full and sum(map(len, left.values())) != sum(map(len, right.values())):
        return None
    empty = frozenset()

    def pair_matches(a, b, x, y):
        p, q = left.get((a, b), empty), right.get((x, y), empty)
        return p == q if induced else p <= q

    def signatures(nodes, pairs):
        outgoing = {n: Counter() for n in nodes}
        incoming = {n: Counter() for n in nodes}
        for (s, t), labels in pairs.items():
            outgoing[s].update(labels)
            incoming[t].update(labels)
        return outgoing, incoming

    lo, li = signatures(pattern.nodes, left)
    ro, ri = signatures(target.nodes, right)
    if full:
        # A bijection preserves the multiplicity of each exact signature.
        # Group candidates once, rather than comparing every node pair.
        def signature(nodes, outgoing, incoming, pairs, n):
            return (nodes[n]["type"] if match_types else None,
                    frozenset(outgoing[n].items()), frozenset(incoming[n].items()),
                    frozenset(pairs.get((n, n), empty)))

        groups = {}
        for x in target.nodes:
            key = signature(target.nodes, ro, ri, right, x)
            groups.setdefault(key, []).append(x)
        keys = {a: signature(pattern.nodes, lo, li, left, a) for a in pattern.nodes}
        if Counter(keys.values()) != {key: len(group) for key, group in groups.items()}:
            return None
        candidates = {a: groups[key] for a, key in keys.items()}
    else:
        candidates = {a: [x for x in target.nodes
                          if (not match_types or pattern.nodes[a]["type"] == target.nodes[x]["type"])
                          and lo[a] <= ro[x] and li[a] <= ri[x]
                          and pair_matches(a, a, x, x)]
                      for a in pattern.nodes}
    order = sorted(pattern.nodes, key=lambda n: (len(candidates[n]), -lo[n].total()-li[n].total()))
    mapping, used, states = {}, set(), 0
    stack = [iter(candidates[order[0]])]
    while stack:
        depth = len(stack) - 1
        a = order[depth]
        x = next(stack[-1], None)
        if x is None:
            stack.pop()
            if stack:
                prior = order[depth-1]
                used.remove(mapping.pop(prior))
            continue
        states += 1
        if states > max_states:
            raise ValueError("subgraph search state budget exhausted")
        if x in used or any(not pair_matches(a, b, x, y) or not pair_matches(b, a, y, x)
                            for b, y in mapping.items()):
            continue
        mapping[a] = x
        used.add(x)
        if len(mapping) == len(order):
            return {n: mapping[n] for n in pattern.nodes}
        stack.append(iter(candidates[order[depth+1]]))
    return None


def graph_isomorphism(left, right, *, predicates=None, match_types=True, max_states=100000):
    """Exact full typed directed graph isomorphism via the induced matcher."""
    return _match_graphs(left, right, predicates=predicates, induced=True,
                         match_types=match_types, max_states=max_states, full=True)



def graph_automorphism(graph, mapping, *, predicates=None, match_types=True, direction="out"):
    """Check a supplied bijection of the graph's node IDs, with no group search.

    A typed Graph checks its stored unique triples, whereas a raw JSON graph
    (nodes/edges arrays) retains every edge occurrence. By default each
    directed, labelled triple and node type must be preserved. Explicit
    direction="both" forgets endpoint orientation but *not* occurrence count:
    reciprocal records remain two occurrences and loops remain one each.

    Predicate and match_types selections restrict only the stated projection.
    Other node/edge metadata, evidence and record order are not matched.
    Malformed graphs/mappings raise ValueError; a valid permutation that
    fails preservation returns False. Expected O(V+E) time and memory.
    """
    if direction not in ("out", "both"):
        raise ValueError("direction must be out or both")
    return _graph_permutation_matches(graph, mapping, predicates=predicates,
                                      match_types=match_types, orientation=direction)


def graph_anti_automorphism(graph, mapping, *, predicates=None, match_types=True):
    """Check whether a supplied vertex bijection reverses every selected arrow.

    An original occurrence (s, p, t) must match (mapping[t], p, mapping[s]).
    Types, predicate labels, loops and occurrence multiplicity are preserved
    exactly as in graph_automorphism. Unlike direction="both", reversing only
    some arrows is not sufficient. A symmetric directed graph can satisfy
    both tests. Numerical flow signs, arbitrary metadata and molecular
    stereochemistry are not inferred or transformed.
    """
    return _graph_permutation_matches(graph, mapping, predicates=predicates,
                                      match_types=match_types, orientation="reverse")


def _graph_permutation_matches(graph, mapping, *, predicates, match_types, orientation):
    if type(match_types) is not bool:
        raise ValueError("match_types must be bool")
    allowed = _predicate_selection(predicates)

    if isinstance(graph, dict):
        from ontolib.knowledgegraph import build_graph
        data = build_graph(graph.get("nodes"), graph.get("edges"))
        nodes = {node["id"]: node for node in data["nodes"]}
        edges, _ = _occurrence_input(
            [(edge["source"], edge.get("relation"), edge["target"]) for edge in data["edges"]], None)
    else:
        from onto import Graph
        if not isinstance(graph, Graph):
            raise ValueError("expected a typed Graph or raw nodes/edges graph")
        nodes = graph.nodes
        edges, _ = _occurrence_input(_edges(graph, None), None)

    if any(not isinstance(n, str) or not n or not isinstance(node, dict) or not isinstance(node.get("type"), str)
           or not node["type"] for n, node in nodes.items()):
        raise ValueError("each graph vertex needs a nonempty string id and type")
    if (not isinstance(mapping, dict) or set(mapping) != set(nodes)
            or any(not isinstance(target, str) for target in mapping.values())
            or set(mapping.values()) != set(nodes)):
        raise ValueError("mapping must be a bijection of all graph node ids")
    if match_types and any(nodes[n]["type"] != nodes[target]["type"]
                           for n, target in mapping.items()):
        return False

    def key(s, p, t):
        if orientation == "both" and s > t:
            s, t = t, s
        return s, p, t

    counts, moved = Counter(), Counter()
    for s, p, t in edges:
        if allowed is None or p in allowed:
            counts[key(s, p, t)] += 1
            a, b = mapping[s], mapping[t]
            if orientation == "reverse":
                a, b = b, a
            moved[key(a, p, b)] += 1
    return counts == moved


def density(graph, *, predicates=None, direction="both"):
    """Simple-projection density, excluding loops; zero for fewer than two nodes.

    Directed density is m/(n*(n-1)); undirected density is 2*m/(n*(n-1)).
    Parallel selected relationships collapse, and isolated nodes count.
    """
    adj = _adjacency(graph, predicates, direction)
    n = len(adj)
    if n < 2:
        return 0.0
    arcs = sum(t != s for s, neighbors in adj.items() for t in neighbors)
    return arcs / (n * (n - 1))


def distance_summary(graph, *, predicates=None, direction="both", weights=None):
    """Eccentricity per node, radius and diameter of the selected projection.

    With no weights, distances count edges; otherwise reuse nonnegative
    Dijkstra costs. An unreachable vertex makes that source's eccentricity
    undefined (None), and the whole graph's radius/diameter undefined.
    Empty graphs have no radius/diameter; a singleton has both zero.
    """
    adj = _adjacency(graph, predicates, direction, weights, nonnegative=True)
    values = {}
    for source in adj:
        if weights is None:
            # Eccentricity needs only distances, not shortest-path multiplicities.
            _, dist = _breadth_first(adj, source)
            values[source] = max(dist.values()) if len(dist) == len(adj) else None
        else:
            dist = _dijkstra(adj, source)["distance"]
            values[source] = (max(dist.values())
                              if all(v is not None for v in dist.values()) else None)
    defined = bool(values) and all(v is not None for v in values.values())
    return {"eccentricity": values,
            "radius": min(values.values()) if defined else None,
            "diameter": max(values.values()) if defined else None}


def same_community(graph, left, right, *, labels):
    """Return one for equal declared partition labels, else zero.

    This is a link-prediction feature, not evidence of an actual edge.
    All graph vertices must have a label; overlapping SLPA memberships
    are not a single partition and are outside this API.
    """
    graph.validate()
    _partition(graph.nodes, labels)
    _require_node(graph.nodes, left)
    _require_node(graph.nodes, right)
    if left == right:
        raise ValueError("link endpoints must differ")
    return int(labels[left] == labels[right])


def degree_counts(graph, *, predicates=None):
    """Per-node directed in/out/total degree, including isolated vertices.

    Count each selected predicate triple once. Distinct parallel relations
    count separately; a self-loop adds one incoming and one outgoing edge.
    These are relation-occurrence counts, not a simple-neighbour degree.
    """
    result = {node: {"in": 0, "out": 0, "total": 0} for node in graph.nodes}
    for source, _, target in _edges(graph, predicates):
        result[source]["out"] += 1
        result[target]["in"] += 1
    for row in result.values():
        row["total"] = row["in"] + row["out"]
    return result


def degree_centrality(graph, *, predicates=None, direction="both", normalized=False):
    """Directed relation-degree centrality from degree_counts.

    "both" means total in+out incidences for this metric, not distinct
    neighbours. Normalization divides by n-1 (singleton/empty => zero);
    loops and parallel relations can yield a value above one.
    """
    if direction not in ("in", "out", "both") or not isinstance(normalized, bool):
        raise ValueError("invalid direction or normalization")
    key = "total" if direction == "both" else direction
    degrees = degree_counts(graph, predicates=predicates)
    if not normalized:
        return {node: row[key] for node, row in degrees.items()}
    denominator = len(degrees) - 1
    return {node: row[key] / denominator if denominator > 0 else 0.0
            for node, row in degrees.items()}


def weakly_connected_components(graph, *, predicates=None):
    """Weak components, including isolates, via the canonical Graph traversal.

    Ignore edge direction for connectivity; preserve node insertion order
    within and among components. Parallel edges do not increase membership.
    """
    selected = _predicate_selection(predicates)
    graph.validate()  # traversal uses the existing indexes; no edge list is needed
    remaining = set(graph.nodes)
    rank = {node: i for i, node in enumerate(graph.nodes)}
    components = []
    for node in graph.nodes:
        if node not in remaining:
            continue
        component = [node, *graph.traverse(node, selected, direction="both")]
        remaining.difference_update(component)
        components.append(sorted(component, key=rank.__getitem__))
    return components


def dag_longest_paths(graph, *, predicates=None, weights=None, start=None):
    """Longest directed paths in a DAG, with predecessors for reconstruction.

    Use the canonical dependency_order cycle gate. Unit weights by default;
    finite negative weights are allowed. Unlike shortest paths, parallel
    relations select the maximum cost. Without start, paths may begin at any
    vertex (zero-length allowed); otherwise unreachable distances are None.
    A cycle anywhere in the selected graph raises CycleError.
    """
    outgoing = {node: {} for node in graph.nodes}
    incoming = {node: set() for node in graph.nodes}
    if start is not None:
        _require_node(outgoing, start)
    for source, predicate, target in _edges(graph, predicates):
        edge = (source, predicate, target)
        if weights is not None and edge not in weights:
            raise ValueError("missing edge weight")
        cost = 1 if weights is None else _number(weights[edge])
        outgoing[source][target] = max(cost, outgoing[source].get(target, cost))
        incoming[target].add(source)
    from onto import dependency_order
    order = dependency_order(incoming)
    dist = dict.fromkeys(outgoing, 0) if start is None else {start: 0}
    parent = {}
    for source in order:
        if source not in dist:
            continue
        for target, cost in outgoing[source].items():
            candidate = _add(dist[source], cost)
            if target not in dist or candidate > dist[target]:
                dist[target], parent[target] = candidate, source
    return _path_result(outgoing, dist, parent)

def critical_path(graph, *, durations, predicates=None, direction="out"):
    """Node-duration CPM for a finish-to-start DAG with zero edge lag.

    By default edges point prerequisite -> dependent; direction="in" uses
    dependent -> prerequisite. Repeated endpoint pairs count only once.
    Each node needs a duration (finite nonnegative int/float or explicit None).
    Unknown durations propagate through earliest times and prevent a global
    completion time, slack or criticality claim. Empty graphs take zero time.
    Exact arithmetic on input decimal spellings preserves tied paths and
    small positive slack. Critical edges use execution direction; path count
    counts all tied source-to-sink vertex paths without enumerating them.
    Assumes unlimited resources; does not establish actual execution timing.
    """
    from fractions import Fraction
    from onto import dependency_order

    if direction not in ("out", "in"):
        raise ValueError("critical path direction must be out or in")
    outgoing = _adjacency(graph, predicates, direction)
    if durations.keys() != outgoing.keys():
        raise ValueError("duration keys must match graph nodes")
    duration = {}
    for node, raw in durations.items():
        if raw is None:
            duration[node] = None
        else:
            if _number(raw) < 0:
                raise ValueError("negative node duration")
            duration[node] = Fraction(str(raw))
    needs = {node: set() for node in outgoing}
    for source, targets in outgoing.items():
        for target in targets:
            needs[target].add(source)
    order = dependency_order(needs)

    def output(value):
        if value is None:
            return None
        try:
            return _number(float(value))
        except OverflowError as error:
            raise ValueError("path duration is not finite") from error

    es, ef = {}, {}
    for node in order:
        previous = [ef[parent] for parent in needs[node]]
        es[node] = None if None in previous else max(previous, default=Fraction(0))
        ef[node] = (None if es[node] is None or duration[node] is None
                    else es[node] + duration[node])
        output(ef[node])

    missing = [node for node in order if duration[node] is None]
    total = None
    slack = dict.fromkeys(order)
    critical = shadowed = critical_edges = path_count = None
    if not missing:
        total = max(ef.values(), default=Fraction(0))
        latest = {}
        for node in reversed(order):
            finish = min((latest[target] for target in outgoing[node]), default=total)
            latest[node] = finish - duration[node]
        critical = [node for node in order if latest[node] == es[node]]
        shadowed = [node for node in order if latest[node] > es[node]]
        slack = {node: output(latest[node] - es[node]) for node in order}
        critical_set = set(critical)
        critical_edges, counts = [], {}
        for node in critical:
            parents = sorted(parent for parent in needs[node]
                             if parent in critical_set and ef[parent] == es[node])
            critical_edges.extend((parent, node) for parent in parents)
            counts[node] = sum(counts[parent] for parent in parents) if needs[node] else 1
        path_count = sum(counts[node] for node in critical if not outgoing[node])
    return {
        "total_duration": output(total),
        "missing_duration_nodes": missing,
        "earliest_start": {node: output(es[node]) for node in order},
        "earliest_finish": {node: output(ef[node]) for node in order},
        "slack": slack,
        "critical_nodes": critical,
        "shadowed_nodes": shadowed,
        "critical_edges": critical_edges,
        "critical_path_count": path_count,
    }


def dag_inventory(graph, *, predicates=None):
    """Read-only DAG layers and counts in graph insertion order.

    A node's zero-based layer equals its longest unweighted predecessor
    path. All nodes participate, including isolates; distinct predicate
    triples count separately. A cyclic projection raises CycleError.
    This reports topology, not coordinates, labels, or rendering.
    """
    selected = _predicate_selection(predicates)
    # Unit-edge distances are mathematically integral; the numeric path
    # provider represents weights as finite floats.
    distance = dag_longest_paths(graph, predicates=selected)["distance"]
    depths = {node: int(depth) for node, depth in distance.items()}
    degrees = degree_counts(graph, predicates=selected)
    layers = [[] for _ in range(max(depths.values(), default=-1)+1)]
    for node, depth in depths.items():
        layers[depth].append(node)
    return {"nodes": len(distance), "edges": sum(row["out"] for row in degrees.values()),
            "roots": [node for node, row in degrees.items() if row["in"] == 0],
            "leaves": [node for node, row in degrees.items() if row["out"] == 0],
            "layers": layers, "max_depth": len(layers), "is_dag": True}


def rooted_tree(graph, *, predicate, root=None, parent_direction="out"):
    """Validate a directed rooted tree and build a reusable structural snapshot.

    Select exactly one predicate. Child -> parent is "out"; reverse is "in".
    All graph vertices participate, including isolated vertices. A singleton
    is a valid tree; an empty graph, multiple roots, multiple parents and
    cycles are not. With no declared root, derive the unique root.
    Returns parent/children, leaves, children-before-parent order and depth
    in edges from root (zero at root). The snapshot does not observe later
    graph changes; rebuild after mutation and do not modify its contents.
    """
    if not isinstance(predicate, str) or not predicate:
        raise ValueError("select one nonempty tree predicate")
    if parent_direction not in ("out", "in"):
        raise ValueError("parent_direction must be out or in")
    adj = _adjacency(graph, (predicate,), parent_direction)
    if not adj or any(not isinstance(n, str) or not n for n in adj):
        raise ValueError("expected nonempty string node IDs in a rooted tree")
    roots = [node for node, parents in adj.items() if not parents]
    if root is not None:
        _require_node(adj, root)
    if len(roots) != 1 or (root is not None and roots[0] != root):
        raise ValueError("expected exactly one declared root")
    root = roots[0]
    children = {node: [] for node in sorted(adj)}
    parent = {root: None}
    for node, parents in adj.items():
        if node == root:
            continue
        if len(parents) != 1:
            raise ValueError("each nonroot must have exactly one selected parent")
        ancestor, = parents
        parent[node] = ancestor
        children[ancestor].append(node)
    for kids in children.values():
        kids.sort()
    from onto import dependency_order
    order = dependency_order(children)
    depth = {root: 0}
    for node in reversed(order):
        for child in children[node]:
            depth[child] = depth[node] + 1
    return {"root": root, "predicate": predicate,
            "parent_direction": parent_direction, "parent": parent,
            "children": children, "order": order, "depth": depth,
            "leaves": [node for node, kids in children.items() if not kids]}


def tree_lca(tree, nodes):
    """Find the unique LCA and distances in an already validated rooted_tree.

    Reuse its parent/depth snapshot without rebuilding or traversing the
    entire graph. O(number of queried vertices * tree height); includes the
    vertex itself. General DAGs with multiple parents use common_ancestors.
    """
    if isinstance(nodes, (str, bytes)):
        raise ValueError("nodes must be a nonempty collection of IDs")
    requested = list(dict.fromkeys(nodes))
    if not requested:
        raise ValueError("nodes must be nonempty")
    parent, depth = tree["parent"], tree["depth"]
    for node in requested:
        _require_node(parent, node)
    ancestor = requested[0]
    for node in requested[1:]:
        a, b = ancestor, node
        while depth[a] > depth[b]:
            a = parent[a]
        while depth[b] > depth[a]:
            b = parent[b]
        while a != b:
            a, b = parent[a], parent[b]
        ancestor = a
    return {"lowest_common_ancestor": ancestor,
            "ancestor_distances": {node: depth[node] - depth[ancestor]
                                   for node in requested}}


def tree_partition_distance(left, right, *, left_predicates=None,
                            right_predicates=None, left_root=None, right_root=None):
    """Symmetric difference of nontrivial clades/splits on identical leaf IDs.

    Use tree_partitions for both projections. Compare rooted with rooted or
    unrooted with unrooted only. Internal IDs and degree-two subdivisions do
    not matter; branch lengths and biological labels are not inferred.
    The normalized distance divides by the sum of partition counts (zero
    when both sets are empty), not by a theoretical maximum for the taxa.
    """
    if (left_root is None) != (right_root is None):
        raise ValueError("compare trees with the same rootedness")
    a = tree_partitions(left, predicates=left_predicates, root=left_root)
    b = tree_partitions(right, predicates=right_predicates, root=right_root)
    if a["leaves"] != b["leaves"]:
        raise ValueError("tree comparison requires identical leaf IDs")
    first = {tuple(row) for row in a["partitions"]}
    second = {tuple(row) for row in b["partitions"]}
    distance = len(first ^ second)
    total = len(first) + len(second)
    def ordered(rows):
        return [list(row) for row in sorted(rows, key=lambda v: (len(v), v))]
    return {"rooted": a["rooted"], "leaves": a["leaves"],
            "shared": ordered(first & second), "left_only": ordered(first - second),
            "right_only": ordered(second - first), "distance": distance,
            "normalized_distance": distance / total if total else 0.0}


def tree_partitions(graph, *, predicates=None, root=None):
    """Nontrivial leaf clades (rooted) or edge bipartitions (unrooted).

    The selected simple undirected projection must be a connected tree with
    at least two vertices; parallel/reciprocal relations collapse, loops are
    rejected. With a root, orient the tree away from it, excluding the root
    from leaves. Without a root, choose the smaller side of each edge split,
    breaking equal-size ties lexicographically. Singleton and full leaf sets
    are excluded. Duplicate partitions (degree-two subdivisions) collapse.
    Return sorted leaf IDs and sorted partitions; IDs must be strings.
    Uses existing adjacency and BFS. Output size can be quadratic.
    """
    adj = _adjacency(graph, predicates, "both")
    if (len(adj) < 2 or any(not isinstance(n, str) for n in adj)
            or any(n in adj[n] for n in adj)
            or sum(map(len, adj.values())) != 2 * (len(adj) - 1)):
        raise ValueError("expected a simple tree projection with string IDs")
    rooted = root is not None
    anchor = root if rooted else min(adj)
    _require_node(adj, anchor)
    _, _, parents, order = _unweighted(adj, anchor)
    if len(order) != len(adj):
        raise ValueError("expected a connected tree projection")
    leaves = {n for n in adj if len(adj[n]) == 1 and (not rooted or n != anchor)}
    descendants = {n: {n} if n in leaves else set() for n in adj}
    partitions = set()
    for node in reversed(order[1:]):
        side = descendants.pop(node)
        parent, = parents[node]
        descendants[parent].update(side)
        if rooted:
            if 1 < len(side) < len(leaves):
                partitions.add(tuple(sorted(side)))
        elif len(side) >= 2 and len(leaves) - len(side) >= 2:
            left, right = tuple(sorted(side)), tuple(sorted(leaves - side))
            partitions.add(min((left, right), key=lambda v: (len(v), v)))
    return {"rooted": rooted, "leaves": sorted(leaves),
            "partitions": [list(v) for v in sorted(partitions, key=lambda v: (len(v), v))]}


def _bipartition(adj):
    colors = {}
    for start in adj:
        if start in colors:
            continue
        colors[start] = 0
        queue = deque([start])
        while queue:
            node = queue.popleft()
            for other in adj[node]:
                if other in colors:
                    if colors[other] == colors[node]:
                        return None
                else:
                    colors[other] = 1 - colors[node]
                    queue.append(other)
    return colors


def bipartite_partition(graph, *, predicates=None):
    """Two-color the undirected projection, including isolated vertices.

    A selected self-loop or odd cycle makes the graph non-bipartite.
    For disconnected components choose the first inserted vertex as color 0.
    Return None when no partition exists; otherwise return both vertex sets.
    """
    adj = _adjacency(graph, predicates, "both")
    colors = _bipartition(adj)
    if colors is None:
        return None
    return {"left": [n for n in adj if colors[n] == 0],
            "right": [n for n in adj if colors[n] == 1]}


def _matching_sides(adj, left):
    """Shared bipartite matching input validation and deterministic sides."""
    if left is None:
        colors = _bipartition(adj)
        if colors is None:
            raise ValueError("graph is not bipartite")
        chosen = {n for n in adj if colors[n] == 0}
    else:
        if isinstance(left, (str, bytes)):
            raise ValueError("left must be a collection of nodes")
        chosen = set(left)
        if not chosen <= adj.keys():
            raise ValueError("unknown partition node")
        if any((u in chosen) == (v in chosen) for u in adj for v in adj[u]):
            raise ValueError("edge within a bipartition side")
    left_nodes = [n for n in adj if n in chosen]
    right_nodes = [n for n in adj if n not in chosen]
    return left_nodes, right_nodes


def hopcroft_karp(graph, *, predicates=None, left=None):
    """Exact maximum-cardinality bipartite matching and minimum vertex cover.

    Parallel relationships collapse to one candidate pair. If left is
    supplied, its complement is the right side; reject any same-side edge.
    Otherwise choose a deterministic bipartition. BFS layers shortest
    alternating paths, and iterative DFS augments along those layers.
    The cover is derived by Konig's theorem. This is not weighted assignment.
    """
    adj = _adjacency(graph, predicates, "both")
    left_nodes, right_nodes = _matching_sides(adj, left)
    lm = dict.fromkeys(left_nodes)
    rm = dict.fromkeys(right_nodes)
    while True:
        dist = {u: 0 for u in left_nodes if lm[u] is None}
        queue = deque(dist)
        shortest = math.inf
        while queue:
            u = queue.popleft()
            if dist[u] >= shortest:
                continue
            for v in adj[u]:
                mate = rm[v]
                if mate is None:
                    shortest = min(shortest, dist[u] + 1)
                elif mate not in dist:
                    dist[mate] = dist[u] + 1
                    queue.append(mate)
        if shortest == math.inf:
            break

        def augment(root):
            stack = [(root, iter(adj[root]))]
            path = []
            while stack:
                u, neighbors = stack[-1]
                v = next(neighbors, None)
                if v is None:
                    dist[u] = math.inf
                    stack.pop()
                    if path:
                        path.pop()
                    continue
                mate = rm[v]
                if mate is None and dist[u] + 1 == shortest:
                    for (a, _), b in zip(stack, path + [v]):
                        lm[a], rm[b] = b, a
                    return True
                if (mate is not None and dist.get(mate, math.inf) == dist[u] + 1
                        and dist.get(mate, math.inf) < shortest):
                    path.append(v)
                    stack.append((mate, iter(adj[mate])))
            return False

        for root in left_nodes:
            if lm[root] is None and dist.get(root) == 0:
                augment(root)

    reachable_left = {u for u in left_nodes if lm[u] is None}
    reachable_right = set()
    queue = deque(u for u in left_nodes if u in reachable_left)
    while queue:
        u = queue.popleft()
        for v in adj[u]:
            if lm[u] == v or v in reachable_right:
                continue
            reachable_right.add(v)
            mate = rm[v]
            if mate is not None and mate not in reachable_left:
                reachable_left.add(mate)
                queue.append(mate)
    pairs = [(u, lm[u]) for u in left_nodes if lm[u] is not None]
    return {
        "pairs": pairs,
        "cardinality": len(pairs),
        "unmatched_left": [u for u in left_nodes if lm[u] is None],
        "unmatched_right": [v for v in right_nodes if rm[v] is None],
        "minimum_vertex_cover": [n for n in adj if
                                 (n in lm and n not in reachable_left) or n in reachable_right],
    }


def eulerian_trail(graph, *, predicates=None, directed=True, start=None):
    """Hierholzer trail using every selected relation triple exactly once.

    Directed mode respects edge direction. Undirected mode keeps reciprocal
    and distinct parallel triples as separate edge occurrences, including
    loops. Original triples are returned in traversal order; the node walk
    identifies the orientation used. Disconnected edge sets or unsuitable
    degree/start conditions return None. Isolated vertices do not invalidate
    a trail; an edgeless graph returns a zero-length circuit.
    """
    if not isinstance(directed, bool):
        raise ValueError("directed must be bool")
    edges = _edges(graph, predicates)
    adj = {n: [] for n in graph.nodes}
    if start is not None:
        _require_node(adj, start)
    if not edges:
        node = start if start is not None else next(iter(adj), None)
        return {"nodes": [node] if node is not None else [], "edges": [], "circuit": True}
    in_degree = Counter()
    for i, (u, _, v) in enumerate(edges):
        adj[u].append((v, i))
        if directed:
            in_degree[v] += 1
        else:
            adj[v].append((u, i))
    if directed:
        imbalance = {u: len(adj[u]) - in_degree[u] for u in adj}
        positive = [u for u in adj if imbalance[u] == 1]
        negative = [u for u in adj if imbalance[u] == -1]
        if (any(abs(d) > 1 for d in imbalance.values())
                or len(positive) != len(negative) or len(positive) > 1):
            return None
        required = positive
    else:
        odd = [u for u in adj if len(adj[u]) % 2]
        if len(odd) not in (0, 2):
            return None
        required = odd
    if start is None:
        start = required[0] if required else next(n for n in adj if adj[n])
    if not adj[start] or (required and start not in required):
        return None
    remaining = {u: iter(values) for u, values in adj.items()}
    used, stack = set(), [(start, None)]
    walk, traversal = [], []
    while stack:
        u, index = stack[-1]
        step = next(remaining[u], None)
        while step is not None and step[1] in used:
            step = next(remaining[u], None)
        if step is None:
            stack.pop()
            walk.append(u)
            if index is not None:
                traversal.append(index)
        else:
            v, index = step
            used.add(index)
            stack.append((v, index))
    if len(used) != len(edges):
        return None
    walk.reverse()
    return {"nodes": walk, "edges": [edges[i] for i in reversed(traversal)],
            "circuit": walk[0] == walk[-1]}


def floyd_warshall(graph, *, predicates=None, direction="out", weights=None):
    """Exact all-pairs shortest paths, including finite negative weights.

    Minimum-cost projection; reject a negative cycle anywhere. Unreachable
    distances are None. Cubic time and quadratic storage, for small graphs.
    """
    adj = _adjacency(graph, predicates, direction, weights)
    nodes = list(adj)
    dist = {u: {v: (0.0 if u == v else math.inf) for v in nodes} for u in nodes}
    for u in nodes:
        for v, cost in adj[u].items():
            dist[u][v] = min(dist[u][v], cost)
    for k in nodes:
        for u in nodes:
            if dist[u][k] == math.inf:
                continue
            for v in nodes:
                if dist[k][v] == math.inf:
                    continue
                dist[u][v] = min(dist[u][v], _add(dist[u][k], dist[k][v]))
        if any(dist[u][u] < 0 for u in nodes):
            raise ValueError("negative cycle")
    return {u: {v: (None if dist[u][v] == math.inf else dist[u][v]) for v in nodes}
            for u in nodes}


def maximal_cliques(graph, *, predicates=None, max_states=100000):
    """Enumerate maximal undirected cliques by pivoted Bron-Kerbosch.

    Singleton isolates are maximal; empty graph returns []. Deterministic
    iterative search. Exhausting the explicit state budget raises rather
    than returning partial results. Exponential output is possible.
    """
    _integer(max_states, "max_states", 1)
    adj = _simple(graph, predicates)
    return _maximal_cliques({n: set(adj[n]) for n in adj}, max_states)


def _maximal_cliques(neighbors, max_states):
    if not neighbors:
        return []
    rank = {n: i for i, n in enumerate(neighbors)}
    stack = [(frozenset(), set(neighbors), set())]
    results = []
    states = 1
    while stack:
        chosen, possible, excluded = stack.pop()
        if not possible and not excluded:
            results.append(sorted(chosen, key=rank.__getitem__))
            continue
        pivot = max(possible | excluded,
                    key=lambda n: (len(possible & neighbors[n]), -rank[n]))
        children = sorted(possible - neighbors[pivot], key=rank.__getitem__)
        for node in children:
            states += 1
            if states > max_states:
                raise ValueError("clique search state budget exhausted")
            stack.append((chosen | {node}, possible & neighbors[node],
                          excluded & neighbors[node]))
            possible.remove(node)
            excluded.add(node)
    return sorted(results, key=lambda group: [rank[n] for n in group])


def maximum_clique(graph, *, predicates=None, max_states=100000):
    """A largest clique, with deterministic ties, using maximal_cliques."""
    cliques = maximal_cliques(graph, predicates=predicates, max_states=max_states)
    return max(cliques, key=len, default=[])


def maximum_independent_set(graph, *, predicates=None, max_states=100000):
    """Largest conflict-free vertex set via the shared complement-clique search.

    Either edge direction represents a conflict; parallel edges do not add
    constraints. A vertex with a selected self-loop is ineligible. The input
    is not modified. Ties follow graph insertion order. Complement adjacency
    can take quadratic space; the search is exponential and explicitly bounded.
    Exceeding max_states raises, never returns an approximate optimum.
    """
    _integer(max_states, "max_states", 1)
    adj = _adjacency(graph, predicates, "both")
    eligible = {node for node in adj if node not in adj[node]}
    complement = {node: eligible - {node} - adj[node].keys()
                  for node in adj if node in eligible}
    return max(_maximal_cliques(complement, max_states), key=len, default=[])


def weighted_bipartite_matching(graph, *, costs, predicates=None, left=None):
    """Maximum-cardinality bipartite matching, then minimum total integer cost.

    Preserve original edge triples in the result; parallel/reciprocal edges
    compete on cost, with insertion-order ties. Signed integer costs are
    shifted by a constant per match before reusing minimum_cost_maximum_flow,
    which accepts nonnegative costs. Since cardinality is optimized first,
    this does not alter the minimizer. This is not the Hungarian algorithm.
    """
    selected = _edges(graph, predicates)
    adj = {node: {} for node in graph.nodes}
    for u, _, v in selected:
        adj[u][v] = adj[v][u] = 1
    left_nodes, right_nodes = _matching_sides(adj, left)
    left_set = set(left_nodes)
    best = {}
    for edge in selected:
        if edge not in costs:
            raise ValueError("missing matching edge cost")
        value = costs[edge]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("matching costs must be integers")
        u, _, v = edge
        pair = (u, v) if u in left_set else (v, u)
        if pair not in best or value < best[pair][0]:
            best[pair] = (value, edge)
    shift = -min(0, min((cost for cost, _ in best.values()), default=0))
    from onto import Graph
    network = Graph()
    source, sink = "source", "sink"
    network.add(source, "Flow")
    network.add(sink, "Flow")
    ids = {n: str(i) for i, n in enumerate(adj)}
    for token in ids.values():
        network.add(token, "Vertex")
    capacities, flow_costs = {}, {}

    def arc(s, t, cost):
        edge = (s, "arc", t)
        network.link(*edge)
        capacities[edge] = 1
        flow_costs[edge] = cost

    for u in left_nodes:
        arc(source, ids[u], 0)
    for v in right_nodes:
        arc(ids[v], sink, 0)
    for (u, v), (cost, _) in best.items():
        arc(ids[u], ids[v], cost + shift)
    result = minimum_cost_maximum_flow(network, source, sink,
                                      capacities=capacities, costs=flow_costs)
    used = {(row["source"], row["target"]) for row in result["flows"] if row["flow"]}
    pairs = [(u, v) for u in left_nodes for v in adj[u] if (ids[u], ids[v]) in used]
    matched_left = {u for u, _ in pairs}
    matched_right = {v for _, v in pairs}
    return {
        "pairs": pairs,
        "edges": [best[pair][1] for pair in pairs],
        "cardinality": result["value"],
        "cost": result["cost"] - shift * result["value"],
        "unmatched_left": [u for u in left_nodes if u not in matched_left],
        "unmatched_right": [v for v in right_nodes if v not in matched_right],
    }


def all_simple_paths(graph, source, target, *, predicates=None, direction="out",
                     cutoff=None, max_states=100000, max_paths=10000):
    """Enumerate vertex-simple paths in deterministic projection order.

    cutoff counts edges; the zero-edge path from a vertex to itself is valid.
    Parallel relations collapse, not duplicate paths. Explicit state/result
    limits raise on exhaustion rather than report a partial enumeration.
    """
    _integer(max_states, "max_states", 1)
    _integer(max_paths, "max_paths", 1)
    adj = _adjacency(graph, predicates, direction)
    _require_node(adj, source)
    _require_node(adj, target)
    if cutoff is None:
        cutoff = len(adj) - 1
    _integer(cutoff, "cutoff", 0)
    result = []
    states = 1
    path, visited = [source], {source}
    stack = [iter(adj[source])]
    if source == target:
        return [path]
    while stack:
        other = next(stack[-1], None) if len(path) - 1 < cutoff else None
        if other is None:
            stack.pop()
            visited.remove(path.pop())
            continue
        if other in visited:
            continue
        states += 1
        if states > max_states:
            raise ValueError("simple path state budget exhausted")
        if other == target:
            if len(result) >= max_paths:
                raise ValueError("simple path result budget exhausted")
            result.append(path + [other])
            continue
        visited.add(other)
        path.append(other)
        stack.append(iter(adj[other]))
    return result


def _hamiltonian_dp(adj, *, start, end, cycle, max_states):
    """Held-Karp subset dynamic program; shared path and tour optimizer."""
    _integer(max_states, "max_states", 1)
    nodes = list(adj)
    n = len(nodes)
    if start is not None:
        _require_node(adj, start)
    if end is not None:
        _require_node(adj, end)
    if not nodes:
        return None
    # Fixed anchor for a cycle is lossless; a free path may start anywhere.
    if cycle and start is None:
        start = nodes[0]
    index = {node: i for i, node in enumerate(nodes)}
    seeds = nodes if start is None else [start]
    if len(seeds) > max_states:
        raise ValueError("Hamiltonian state budget exhausted")
    distance = {(1 << index[node], node): 0.0 for node in seeds}
    parent = dict.fromkeys(distance)
    layer = list(distance)
    for _ in range(1, n):
        next_layer = []
        for state in layer:
            mask, u = state
            for v, weight in adj[u].items():
                bit = 1 << index[v]
                if mask & bit:
                    continue
                key = mask | bit, v
                candidate = _add(distance[state], weight)
                if key not in distance:
                    if len(distance) >= max_states:
                        raise ValueError("Hamiltonian state budget exhausted")
                    next_layer.append(key)
                elif candidate >= distance[key]:
                    continue
                distance[key], parent[key] = candidate, state
        if not next_layer:
            return None
        layer = next_layer
    best, best_cost = None, math.inf
    for state in layer:
        _, u = state
        if end is not None and u != end:
            continue
        cost = distance[state]
        if cycle:
            if start not in adj[u]:
                continue
            cost = _add(cost, adj[u][start])
        if cost < best_cost:
            best, best_cost = state, cost
    if best is None:
        return None
    path = []
    while best is not None:
        path.append(best[1])
        best = parent[best]
    path.reverse()
    if cycle:
        path.append(start)
    return {"path": path, "distance": best_cost}


def hamiltonian_path(graph, *, start=None, end=None, cycle=False, predicates=None,
                     direction="out", max_states=100000):
    """Exact Hamiltonian path or cycle through all selected graph vertices.

    Return vertex IDs, or None if no path exists. Directed cycles require
    at least two vertices; undirected simple cycles require at least three.
    A singleton path is valid. Cycle mode fixes its closing vertex to start.
    State-budget exhaustion is an error, not evidence of infeasibility.
    """
    if not isinstance(cycle, bool) or (cycle and end is not None):
        raise ValueError("invalid Hamiltonian cycle/end combination")
    _integer(max_states, "max_states", 1)
    adj = _adjacency(graph, predicates, direction)
    if start is not None:
        _require_node(adj, start)
    if end is not None:
        _require_node(adj, end)
    if cycle and len(adj) < (3 if direction == "both" else 2):
        return None
    result = _hamiltonian_dp(adj, start=start, end=end, cycle=cycle,
                             max_states=max_states)
    return result["path"] if result is not None else None


def traveling_salesman(graph, *, start=None, predicates=None, direction="both",
                       weights=None, max_states=100000):
    """Exact minimum-cost closed Hamiltonian tour using Held-Karp.

    Uses actual projected edges, not metric closure, and never revisits an
    intermediate vertex. Missing tours return None. A singleton is a
    zero-cost tour; a two-vertex tour uses the return edge (twice the same
    projected edge in undirected mode). Nonnegative finite edge costs.
    Exponential state budget is enforced before inserting each new state.
    """
    _integer(max_states, "max_states", 1)
    adj = _adjacency(graph, predicates, direction, weights, nonnegative=True)
    if start is not None:
        _require_node(adj, start)
    if len(adj) == 1:
        node = next(iter(adj))
        return {"path": [node, node], "distance": 0.0}
    return _hamiltonian_dp(adj, start=start, end=None, cycle=True,
                           max_states=max_states)


def graph_matrices(graph, *, predicates=None, weights=None):
    """Dense adjacency, degree and Laplacian matrices of an undirected graph.

    The symmetric minimum-cost projection is used with nonnegative weights,
    and self-loops are ignored. D = diag(row sums), L = D - A, and normalized
    L = D^(-1/2) L D^(-1/2); isolate rows/columns are zero. Matrix indices
    follow returned node_ids. These are spectral-analysis inputs, not an
    eigensolver or a spectral clustering implementation.
    """
    adj = _adjacency(graph, predicates, "both", weights, nonnegative=True)
    nodes = list(adj)
    a = [[0.0 if u == v else adj[u].get(v, 0.0) for v in nodes] for u in nodes]
    degree = [math.fsum(row) for row in a]
    d = [[degree[i] if i == j else 0.0 for j in range(len(nodes))]
         for i in range(len(nodes))]
    laplacian = [[d[i][j] - a[i][j] for j in range(len(nodes))]
                 for i in range(len(nodes))]
    roots = [math.sqrt(value) for value in degree]
    normalized = [[(laplacian[i][j] / roots[i] / roots[j]
                    if roots[i] and roots[j] else 0.0)
                   for j in range(len(nodes))] for i in range(len(nodes))]
    return {"node_ids": nodes, "adjacency": a, "degree": d,
            "laplacian": laplacian, "normalized_laplacian": normalized}


def katz_score(graph, left, right, *, attenuation=0.1, tolerance=1e-10,
               max_iterations=1000, predicates=None, direction="out"):
    """Infinite Katz walk-series approximation with a certified tail bound.

    Reuse the finite-length walk expansion. Require the sufficient (not
    necessary) contraction condition alpha * maximum out-degree < 1.
    Report the truncated sum, tail upper bound, iterations and convergence;
    do not claim the infinite sum is exact or converged after a budget stop.
    """
    _integer(max_iterations, "max_iterations", 1)
    alpha = _number(attenuation)
    tolerance = _number(tolerance)
    if not 0 < alpha < 1 or tolerance <= 0:
        raise ValueError("invalid Katz attenuation or tolerance")
    adj = _adjacency(graph, predicates, direction)
    _require_node(adj, left)
    _require_node(adj, right)
    q = alpha * max(map(len, adj.values()), default=0)
    if q >= 1:
        raise ValueError("Katz contraction bound must be below one")
    mass, terms = {left: 1.0}, []
    bound = math.inf
    for iteration in range(1, max_iterations + 1):
        mass = _katz_step(adj, mass, alpha)
        terms.append(mass.get(right, 0.0))
        bound = math.fsum(mass.values()) * q / (1 - q)
        if bound <= tolerance:
            break
    return {"score": math.fsum(terms), "tail_bound": bound,
            "iterations": iteration, "converged": bound <= tolerance}


def weisfeiler_lehman_hash(graph, *, predicates=None, iterations=3, match_types=True):
    """Typed, directed 1-WL neighborhood fingerprint, independent of node IDs.

    Preserve predicate labels and edge direction. Include initial and refined
    color histograms; ignore non-type node properties. Identical hashes are
    candidates, NOT proof of isomorphism: use graph_isomorphism for that.
    This is a local SHA-256 representation, not NetworkX hash compatibility.
    """
    _integer(iterations, "iterations", 0)
    if type(match_types) is not bool:
        raise ValueError("match_types must be bool")

    def digest(value):
        return hashlib.sha256(json.dumps(value, separators=(",", ":"),
                                         ensure_ascii=True).encode("ascii")).hexdigest()

    adjacency = {node: [] for node in graph.nodes}
    for s, p, t in _edges(graph, predicates):
        adjacency[s].append(("out", p, t))
        adjacency[t].append(("in", p, s))
    colors = {n: digest(["type", graph.nodes[n]["type"]] if match_types else [])
              for n in adjacency}
    history = [sorted(Counter(colors.values()).items())]
    for _ in range(iterations):
        colors = {n: digest([colors[n], sorted((d, p, colors[v])
                                                for d, p, v in adjacency[n])])
                  for n in adjacency}
        history.append(sorted(Counter(colors.values()).items()))
    return digest(["onto-wl/1", match_types, iterations, history])


def fast_random_projection(graph, dimensions, *, predicates=None, direction="both",
                           iteration_weights=(0.0, 1.0, 1.0), self_influence=0.0, seed=0):
    """Small unweighted topology-only FastRP reference (normalized propagation).

    Very sparse random projections (+/-1 with probability 1/6 each, else zero)
    followed by repeated neighborhood means. Sum L2-normalized intermediate
    vectors with the given weights and optional initial-vector contribution.
    The common sqrt(3) projection scale cancels in normalization. Zero rows
    stay zero on normalization, and a node without neighbors has zero later
    rows. Fixed node IDs, seed, and parameters give deterministic results.
    Parallel relations collapse to one neighbor, and self loops participate.
    No property projection, degree scaling, training or GDS compatibility.
    Use neighbors for cosine top-k over the output.
    """
    _integer(dimensions, "dimensions", 1)
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    if isinstance(iteration_weights, (str, bytes)):
        raise ValueError("iteration_weights must be numeric weights")
    coefficients = [_number(w) for w in iteration_weights]
    self_influence = _number(self_influence)
    if not any([self_influence, *coefficients]):
        raise ValueError("at least one coefficient must be nonzero")
    adj = _adjacency(graph, predicates, direction)
    rng = random.Random(seed)
    previous = {n: [float((1, -1, 0, 0, 0, 0)[rng.randrange(6)])
                    for _ in range(dimensions)] for n in sorted(adj)}
    result = {n: [0.0] * dimensions for n in adj}

    def accumulate(rows, weight):
        if not weight:
            return
        for n, row in rows.items():
            norm = math.hypot(*row)
            if norm:
                result[n] = [_add(a, weight * (b / norm))
                             for a, b in zip(result[n], row)]

    accumulate(previous, self_influence)
    if coefficients:
        # Preserve the summation order, but prepare it once for all dimensions/steps.
        adj = {n: tuple(sorted(neighbors)) if neighbors else () for n, neighbors in adj.items()}
    for coefficient in coefficients:
        previous = {
            n: [math.fsum(previous[v][i] for v in neighbors) / len(neighbors)
                for i in range(dimensions)] if neighbors else [0.0] * dimensions
            for n, neighbors in adj.items()
        }
        accumulate(previous, coefficient)
    return result


def neighbors(vectors, *, k=5, floor=0.0):
    """🧭 Each vector's ``k`` nearest others by cosine (id → [(id, score)], best first, ties by id; none under ``floor``).
    The vectors are a host's embeddings (packed or as floats), all of one length; a graph keeps the table, so a reader
    walks to what is near without the model."""
    unit = {}
    for key, vector in vectors.items():
        if isinstance(vector, str):
            from .knowledgegraph import unpack_vector
            values = unpack_vector(vector)
        else:
            values = list(vector)
        norm = math.sqrt(sum(x * x for x in values)) or 1.0
        unit[key] = [x / norm for x in values]
    if len({len(v) for v in unit.values()}) > 1:
        raise ValueError("neighbors needs vectors of one length")
    table = {}
    for key, mine in unit.items():
        scored = ((other, sum(a * b for a, b in zip(mine, theirs))) for other, theirs in unit.items() if other != key)
        table[key] = sorted(((o, round(s, 4)) for o, s in scored if s >= floor), key=lambda os: (-os[1], os[0]))[:k]
    return table


def _numeric_distance_parameters(length, weights, scales, active):
    from .knowledgegraph import _numeric_values
    if len(weights) != length or len(scales) != length:
        raise ValueError("weights and scales must match numeric dimensions")
    w = _numeric_values(weights, length=length)
    s = _numeric_values(scales, length=length)
    if any(v < 0 for v in w) or any(v <= 0 for v in s):
        raise ValueError("weights must be nonnegative and scales positive")
    if active is None:
        active = tuple(range(length))
    active = tuple(active)
    if not active or any(
        isinstance(i, bool) or not isinstance(i, int) or i not in range(length) for i in active
    ) or len(set(active)) != len(active):
        raise ValueError("active dimensions must be unique valid integer indices")
    total = math.fsum(w[i] for i in active)
    if total <= 0:
        raise ValueError("at least one active weight must be positive")
    return w, s, tuple(i for i in active if w[i] > 0), total


def _weighted_rms_values(a, b, w, s, active, total):
    # Only positive-weight coordinates contribute; retain their original order.
    score = math.sqrt(math.fsum(w[i] * ((a[i] - b[i]) / s[i]) ** 2
                                for i in active) / total)
    if not math.isfinite(score):
        raise ValueError("nonfinite numeric distance")
    return score


def weighted_rms(a, b, *, weights, scales, active=None):
    """Distance in original units; unlike cosine, proportional quantities differ."""
    from .knowledgegraph import _numeric_values
    a = _numeric_values(a)
    b = _numeric_values(b, length=len(a))
    return _weighted_rms_values(a, b, *_numeric_distance_parameters(len(a), weights, scales, active))


def numeric_search(index, query, *, k=5, weights=None, scales=None, active=None,
                   exclude=(), expected_source_sha256=None):
    """Exact nearest numeric vectors; increasing RMS distance, stable id ties.

    Distance parameters are validated once per search, including empty results.
    """
    from .knowledgegraph import (_numeric_values, _validate_numeric_dimensions,
                                 _validate_numeric_ids, _validate_numeric_source)
    if not isinstance(index, dict) or index.get("schema") != "kg-numeric-vectors/1":
        raise ValueError("unsupported numeric vector index schema")
    if expected_source_sha256 is not None and index.get("source_sha256") != expected_source_sha256:
        raise ValueError("numeric vector index source SHA256 mismatch")
    if not isinstance(k, int) or isinstance(k, bool) or k < 1:
        raise ValueError("k must be a positive integer")
    _validate_numeric_source(index.get("source_sha256"))
    _validate_numeric_dimensions(index.get("dimensions"))
    docs = index.get("docs")
    _validate_numeric_ids(docs)
    dimensions = len(index["dimensions"])
    query = _numeric_values(query, length=dimensions)
    weights = [1.0] * dimensions if weights is None else weights
    scales = [1.0] * dimensions if scales is None else scales
    excluded = set(exclude)
    # Validate once, even when every candidate is excluded.
    params = _numeric_distance_parameters(dimensions, weights, scales, active)
    scored = ((_weighted_rms_values(query, _numeric_values(vector, length=dimensions), *params), key)
              for key, vector in docs.items() if key not in excluded)
    return [(key, score) for score, key in heapq.nsmallest(k, scored)]
