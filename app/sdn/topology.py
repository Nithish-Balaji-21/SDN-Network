"""Spine-leaf (Clos) fabric topology definition and candidate path lookup."""

from __future__ import annotations

import networkx as nx

from app.schemas import TopologyLink, TopologyNode, TopologySnapshot


class SpineLeafTopology:
    """2-spine, 2-leaf, 4-host Clos fabric topology."""

    def __init__(self) -> None:
        self.nodes: list[TopologyNode] = [
            TopologyNode(id="s1", label="Spine 1", role="spine", dpid=257),
            TopologyNode(id="s2", label="Spine 2", role="spine", dpid=258),
            TopologyNode(id="l1", label="Leaf 1", role="leaf", dpid=513),
            TopologyNode(id="l2", label="Leaf 2", role="leaf", dpid=514),
            TopologyNode(id="h1", label="Host 1", role="host", ip="10.0.0.1"),
            TopologyNode(id="h2", label="Host 2", role="host", ip="10.0.0.2"),
            TopologyNode(id="h3", label="Host 3", role="host", ip="10.0.0.3"),
            TopologyNode(id="h4", label="Host 4", role="host", ip="10.0.0.4"),
        ]
        link_specs = [
            ("h1-l1", "h1", "l1", 5.0, 0.8),
            ("h2-l1", "h2", "l1", 5.0, 0.8),
            ("h3-l2", "h3", "l2", 5.0, 0.8),
            ("h4-l2", "h4", "l2", 5.0, 0.8),
            ("l1-s1", "l1", "s1", 10.0, 1.2),
            ("l1-s2", "l1", "s2", 10.0, 1.2),
            ("l2-s1", "l2", "s1", 10.0, 1.2),
            ("l2-s2", "l2", "s2", 10.0, 1.2),
        ]
        self.base_links: list[TopologyLink] = [
            TopologyLink(id=lid, source=src, target=dst, capacity_mbps=cap, base_latency_ms=lat)
            for lid, src, dst, cap, lat in link_specs
        ]
        self.graph = nx.Graph()
        for node in self.nodes:
            self.graph.add_node(node.id, role=node.role)
        for link in self.base_links:
            self.graph.add_edge(
                link.source,
                link.target,
                link_id=link.id,
                capacity_mbps=link.capacity_mbps,
                base_latency_ms=link.base_latency_ms,
            )

    def get_candidate_paths(self, src: str, dst: str) -> list[list[str]]:
        """Return all equal-cost shortest paths between src and dst."""
        if src not in self.graph or dst not in self.graph:
            return []
        try:
            return list(nx.all_shortest_paths(self.graph, src, dst))
        except nx.NetworkXNoPath:
            return []

    def path_link_ids(self, path: list[str]) -> list[str]:
        """Map a node path [h1, l1, s1, l2, h3] to canonical link IDs."""
        ids: list[str] = []
        for idx in range(len(path) - 1):
            edge_data = self.graph.get_edge_data(path[idx], path[idx + 1])
            if edge_data and "link_id" in edge_data:
                ids.append(str(edge_data["link_id"]))
        return ids

    def snapshot(
        self,
        utilizations: dict[str, float] | None = None,
        queue_depths: dict[str, float] | None = None,
    ) -> TopologySnapshot:
        """Return a TopologySnapshot populated with current link utilizations."""
        utils = utilizations or {}
        queues = queue_depths or {}
        links = [
            link.model_copy(
                update={
                    "utilization_pct": round(min(100.0, max(0.0, utils.get(link.id, 0.0))), 2),
                    "queue_depth_pkts": round(max(0.0, queues.get(link.id, 0.0)), 2),
                }
            )
            for link in self.base_links
        ]
        return TopologySnapshot(nodes=self.nodes, links=links)
