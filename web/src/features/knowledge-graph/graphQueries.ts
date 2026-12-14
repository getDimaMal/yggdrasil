import type {MapEdge, MapNode} from "./knowledgeGraph.model";

export function indexNodes(nodes: MapNode[]) {
    return new Map(nodes.map((node) => [node.id, node]));
}

export type NodeRelation = "child" | "parent" | "dependent" | "prerequisite";

export function getNodeDetails(
    node: MapNode | undefined,
    nodesById: Map<string, MapNode>,
    edges: MapEdge[],
    visibleIds: Set<string>,
) {
    if (!node) {
        return undefined;
    }

    const related = edges.flatMap((edge) => {
        if (edge.source !== node.id && edge.target !== node.id) {
            return [];
        }

        const outgoing = edge.source === node.id;
        const other = nodesById.get(outgoing ? edge.target : edge.source);
        const relation: NodeRelation =
            edge.type === "contains"
                ? outgoing
                    ? "child"
                    : "parent"
                : outgoing
                  ? "dependent"
                  : "prerequisite";

        return other ? [{edgeId: edge.id, node: other, relation}] : [];
    });

    return {node, related, outsideSelection: !visibleIds.has(node.id)};
}

export function getGraphFocus(selectedId: string, edges: MapEdge[]) {
    const nodeIds = new Set([selectedId]);
    const edgeIds = new Set<string>();
    const hierarchy = {source: new Map<string, MapEdge[]>(), target: new Map<string, MapEdge[]>()};
    const directions = ["source", "target"] as const;

    for (const edge of edges) {
        if (edge.type === "contains") {
            for (const direction of directions) {
                const nodeId = edge[direction];
                const adjacent = hierarchy[direction].get(nodeId) ?? [];
                adjacent.push(edge);
                hierarchy[direction].set(nodeId, adjacent);
            }
        } else if (edge.target === selectedId) {
            nodeIds.add(edge.source);
            edgeIds.add(edge.id);
        }
    }

    // Follow ancestors and descendants separately so siblings stay outside the branch.
    for (const direction of directions) {
        const otherEnd = direction === "source" ? "target" : "source";
        const visited = new Set([selectedId]);
        const queue = [selectedId];
        for (const nodeId of queue) {
            for (const edge of hierarchy[direction].get(nodeId) ?? []) {
                const neighbor = edge[otherEnd];
                nodeIds.add(neighbor);
                edgeIds.add(edge.id);
                if (!visited.has(neighbor)) {
                    visited.add(neighbor);
                    queue.push(neighbor);
                }
            }
        }
    }

    return {nodeIds, edgeIds};
}
