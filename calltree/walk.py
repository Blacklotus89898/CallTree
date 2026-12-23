"""Cut a bounded subgraph out of the full graph, breadth-first from one entry."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field

from .model import Edge, Graph


@dataclass
class SubGraph:
    entry: str
    nodes: list[str] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    truncated: dict[str, int] = field(default_factory=dict)  # node -> callees left out


def walk(graph: Graph, entry: str, depth: int, max_nodes: int, show_external: bool) -> SubGraph:
    adj: dict[str, list[Edge]] = defaultdict(list)
    for e in graph.edges:
        if show_external or e.kind != "external":
            adj[e.src].append(e)
    for v in adj.values():
        v.sort(key=lambda e: e.dst)
    sub = SubGraph(entry, [entry])
    seen = {entry}
    queue = deque([(entry, 0)])
    while queue:
        node, d = queue.popleft()
        hidden = set()
        for e in adj.get(node, []):
            if e.dst in seen:
                sub.edges.append(e)
            elif d >= depth or len(sub.nodes) >= max_nodes:
                hidden.add(e.dst)
            else:
                seen.add(e.dst)
                sub.nodes.append(e.dst)
                sub.edges.append(e)
                queue.append((e.dst, d + 1))
        if hidden:
            sub.truncated[node] = len(hidden)
    return sub
