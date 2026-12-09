import type {TBlock, TConnection} from '@gravity-ui/graph';

import type {MapEdge, MapNode} from './model';

const BLOCK_WIDTH = 235;
const BLOCK_HEIGHT = 32;
const INDENT = 14;
const LANE_WIDTH = 320;
const ROW_HEIGHT = 40;

export const EDGE_COLORS = {
    contains: '#87968f',
    prerequisite: '#307f70',
    crossDomain: '#805ba2',
};

export function toGraphEntities(nodes: MapNode[], edges: MapEdge[]) {
    const byId = new Map(nodes.map((node) => [node.id, node]));
    const byDomain = new Map<string, MapNode[]>();
    for (const node of nodes) {
        const lane = byDomain.get(node.domain) ?? [];
        lane.push(node);
        byDomain.set(node.domain, lane);
    }

    const children = new Map<string, string[]>();
    const hasParent = new Set<string>();
    for (const edge of edges) {
        if (edge.type === 'contains' &&
            byId.get(edge.source)?.domain === byId.get(edge.target)?.domain) {
            const siblings = children.get(edge.source) ?? [];
            siblings.push(edge.target);
            children.set(edge.source, siblings);
            hasParent.add(edge.target);
        }
    }

    const blocks: TBlock[] = [];
    const placed = new Set<string>();
    let column = 0;
    for (const lane of byDomain.values()) {
        let row = 0;
        const roots = lane.filter((node) => !hasParent.has(node.id));
        // Visit each subtree before moving to the next branch in its domain.
        // The appended lane also covers data without a visible root.
        for (const start of [...roots, ...lane]) {
            const stack = [{id: start.id, depth: 0}];
            while (stack.length) {
                const next = stack.pop();
                if (!next || placed.has(next.id)) {
                    continue;
                }
                const node = byId.get(next.id);
                if (!node) {
                    continue;
                }
                placed.add(node.id);
                blocks.push({
                    id: node.id,
                    is: node.type === 'domain' ? 'domain' : 'node',
                    name: node.name,
                    x: column * LANE_WIDTH + Math.min(next.depth, 4) * INDENT,
                    y: row * ROW_HEIGHT,
                    width: BLOCK_WIDTH,
                    height: BLOCK_HEIGHT,
                });
                row += 1;
                const descendants = children.get(node.id) ?? [];
                for (let index = descendants.length - 1; index >= 0; index -= 1) {
                    stack.push({id: descendants[index], depth: next.depth + 1});
                }
            }
        }
        column += 1;
    }

    const connections = edges.map((edge): TConnection => {
        const prerequisite = edge.type === 'prerequisite';
        const crossDomain = byId.get(edge.source)?.domain !== byId.get(edge.target)?.domain;
        const color = prerequisite && crossDomain ? EDGE_COLORS.crossDomain : EDGE_COLORS[edge.type];
        return {
            id: edge.id,
            sourceBlockId: edge.source,
            targetBlockId: edge.target,
            dashed: prerequisite,
            styles: {background: color},
        };
    });
    return {blocks, connections};
}
