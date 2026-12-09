import type {TBlock, TMultipointConnection, TRect} from '@gravity-ui/graph';

import type {MapEdge, MapNode} from './model';

const BLOCK_WIDTH = 235;
const BLOCK_HEIGHT = 32;
const COLUMN_WIDTH = BLOCK_WIDTH + 92;
const ROW_HEIGHT = 40;
const DISCIPLINE_GAP = 16;
const LEVEL_ORDER = ['', 'Foundation', 'Bachelor', 'Master'];
const BAND_LEFT = -208;
const BAND_PADDING = 18;
const BAND_GAP = 42;

export const EDGE_COLORS = {
    contains: '#87968f',
    prerequisite: '#307f70',
    crossDomain: '#805ba2',
};

const HIGHLIGHTED_EDGE_COLORS = {
    contains: '#236450',
    prerequisite: '#167564',
    crossDomain: '#75419a',
};

interface PositionedBlock {
    block: TBlock;
    depth: number;
    level: string;
}

interface LevelBand {
    level: string;
    rect: TRect;
}

export function blockConnectionPoint({x, y, height}: Pick<TBlock, 'x' | 'y' | 'height'>,
    direction: 'in' | 'out') {
    return {x, y: y + height * (direction === 'out' ? 0.75 : 0.5)};
}

function hierarchyRoute(source: PositionedBlock, target: PositionedBlock, targetBandTop: number) {
    const start = blockConnectionPoint(source.block, 'out');
    const end = blockConnectionPoint(target.block, 'in');
    const trackOffset = Math.max(16, 48 - source.depth * 9);
    const sourceTrack = start.x - trackOffset;

    if (start.x === end.x) {
        return [start, {x: sourceTrack, y: start.y}, {x: sourceTrack, y: end.y}, end];
    }

    // Cross between columns above the target band rows, which can have different gaps.
    const targetTrack = end.x - trackOffset;
    const gapY = targetBandTop + BAND_PADDING / 2;
    return [
        start,
        {x: sourceTrack, y: start.y},
        {x: sourceTrack, y: gapY},
        {x: targetTrack, y: gapY},
        {x: targetTrack, y: end.y},
        end,
    ];
}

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

    const placed = new Map<string, PositionedBlock>();
    const maxHeightByLevel = new Map<string, number>();
    let column = 0;
    for (const lane of byDomain.values()) {
        const lastRowByLevel = new Map<string, {y: number; disciplineId: string | null}>();
        const roots = lane.filter((node) => !hasParent.has(node.id));
        // Visit each subtree before moving to the next branch in its domain.
        // The appended lane also covers data without a visible root.
        for (const start of [...roots, ...lane]) {
            const stack: {id: string; depth: number; disciplineId: string | null}[] = [
                {id: start.id, depth: 0, disciplineId: null},
            ];
            while (stack.length) {
                const next = stack.pop();
                if (!next || placed.has(next.id)) {
                    continue;
                }
                const node = byId.get(next.id);
                if (!node) {
                    continue;
                }
                const disciplineId = node.type === 'discipline' ? node.id : next.disciplineId;
                const previous = lastRowByLevel.get(node.level);
                const gap = previous && previous.disciplineId !== disciplineId ? DISCIPLINE_GAP : 0;
                const y = previous ? previous.y + ROW_HEIGHT + gap : 0;
                lastRowByLevel.set(node.level, {y, disciplineId});
                maxHeightByLevel.set(node.level, Math.max(y + BLOCK_HEIGHT, maxHeightByLevel.get(node.level) ?? 0));
                placed.set(node.id, {
                    depth: next.depth,
                    level: node.level,
                    block: {
                        id: node.id,
                        is: node.type === 'domain' || node.type === 'discipline' ? node.type : 'node',
                        name: node.name,
                        x: column * COLUMN_WIDTH,
                        y,
                        width: BLOCK_WIDTH,
                        height: BLOCK_HEIGHT,
                    },
                });
                const descendants = children.get(node.id) ?? [];
                for (let index = descendants.length - 1; index >= 0; index -= 1) {
                    stack.push({id: descendants[index], depth: next.depth + 1, disciplineId});
                }
            }
        }
        column += 1;
    }

    const width = (column - 1) * COLUMN_WIDTH + BLOCK_WIDTH + BAND_PADDING - BAND_LEFT;
    const bands = new Map<string, LevelBand>();
    let y = 0;
    for (const level of new Set([...LEVEL_ORDER, ...maxHeightByLevel.keys()])) {
        const contentHeight = maxHeightByLevel.get(level);
        if (contentHeight === undefined) {
            continue;
        }
        const height = contentHeight + 2 * BAND_PADDING;
        bands.set(level, {level, rect: {x: BAND_LEFT, y, width, height}});
        y += height + BAND_GAP;
    }
    for (const {block, level} of placed.values()) {
        block.y += (bands.get(level)?.rect.y ?? 0) + BAND_PADDING;
    }

    const connections = edges.map((edge) => {
        const prerequisite = edge.type === 'prerequisite';
        const crossDomain = byId.get(edge.source)?.domain !== byId.get(edge.target)?.domain;
        const kind = prerequisite && crossDomain ? 'crossDomain' : edge.type;
        const source = placed.get(edge.source);
        const target = placed.get(edge.target);
        return {
            id: edge.id,
            sourceBlockId: edge.source,
            targetBlockId: edge.target,
            dashed: prerequisite,
            points: !prerequisite && source && target
                ? hierarchyRoute(source, target, bands.get(target.level)?.rect.y ?? 0)
                : undefined,
            styles: {
                background: EDGE_COLORS[kind],
                selectedBackground: HIGHLIGHTED_EDGE_COLORS[kind],
            },
        } satisfies TMultipointConnection;
    });

    return {
        blocks: Array.from(placed.values(), ({block}) => block),
        connections,
        levelBands: [...bands.values()],
        bounds: {x: BAND_LEFT, y: 0, width, height: Math.max(0, y - BAND_GAP)},
    };
}

export function getGraphFocus(selectedId: string, edges: MapEdge[]) {
    const nodeIds = new Set([selectedId]);
    const edgeIds = new Set<string>();
    const hierarchy = {source: new Map<string, MapEdge[]>(), target: new Map<string, MapEdge[]>()};
    const directions = ['source', 'target'] as const;

    for (const edge of edges) {
        if (edge.type === 'contains') {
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
        const otherEnd = direction === 'source' ? 'target' : 'source';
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
