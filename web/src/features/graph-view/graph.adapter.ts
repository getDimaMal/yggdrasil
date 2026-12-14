import type {TBlock, TMultipointConnection, TRect} from "@gravity-ui/graph";

import type {GraphEdge, GraphNode} from "./graphView.model";

const BLOCK_WIDTH = 235;
const BLOCK_HEIGHT = 32;
const COLUMN_WIDTH = BLOCK_WIDTH + 92;
const ROW_HEIGHT = 40;
const BRANCH_GAP = 16;
const BAND_LEFT = -208;
const BAND_PADDING = 18;
const BAND_GAP = 42;

export const EDGE_COLORS = {
    hierarchy: "#87968f",
    dependency: "#307f70",
    crossGroupDependency: "#805ba2",
};

const HIGHLIGHTED_EDGE_COLORS = {
    hierarchy: "#236450",
    dependency: "#167564",
    crossGroupDependency: "#75419a",
};

interface PositionedBlock {
    block: TBlock;
    depth: number;
    band: string;
}

interface Band {
    band: string;
    rect: TRect;
}

export function blockConnectionPoint(
    {x, y, height}: Pick<TBlock, "x" | "y" | "height">,
    direction: "in" | "out",
) {
    return {x, y: y + height * (direction === "out" ? 0.75 : 0.5)};
}

function hierarchyRoute(source: PositionedBlock, target: PositionedBlock, targetBandTop: number) {
    const start = blockConnectionPoint(source.block, "out");
    const end = blockConnectionPoint(target.block, "in");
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

export function toGraphEntities(
    nodes: GraphNode[],
    edges: GraphEdge[],
    bandOrder: readonly string[],
) {
    const byId = new Map(nodes.map((node) => [node.id, node]));
    const byGroup = new Map<string, GraphNode[]>();
    for (const node of nodes) {
        const lane = byGroup.get(node.group) ?? [];
        lane.push(node);
        byGroup.set(node.group, lane);
    }

    const children = new Map<string, string[]>();
    const hasParent = new Set<string>();
    for (const edge of edges) {
        if (
            edge.kind === "hierarchy" &&
            byId.get(edge.source)?.group === byId.get(edge.target)?.group
        ) {
            const siblings = children.get(edge.source) ?? [];
            siblings.push(edge.target);
            children.set(edge.source, siblings);
            hasParent.add(edge.target);
        }
    }

    const placed = new Map<string, PositionedBlock>();
    const maxHeightByBand = new Map<string, number>();
    let column = 0;
    for (const lane of byGroup.values()) {
        const lastRowByBand = new Map<string, {y: number; branchId: string | null}>();
        const roots = lane.filter((node) => !hasParent.has(node.id));
        // Visit each subtree before moving to the next branch in its group.
        // The appended lane also covers data without a visible root.
        for (const start of [...roots, ...lane]) {
            const stack: {id: string; depth: number; branchId: string | null}[] = [
                {id: start.id, depth: 0, branchId: null},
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
                const branchId = node.kind === "branch" ? node.id : next.branchId;
                const previous = lastRowByBand.get(node.band);
                const gap = previous && previous.branchId !== branchId ? BRANCH_GAP : 0;
                const y = previous ? previous.y + ROW_HEIGHT + gap : 0;
                lastRowByBand.set(node.band, {y, branchId});
                maxHeightByBand.set(
                    node.band,
                    Math.max(y + BLOCK_HEIGHT, maxHeightByBand.get(node.band) ?? 0),
                );
                placed.set(node.id, {
                    depth: next.depth,
                    band: node.band,
                    block: {
                        id: node.id,
                        is: node.kind,
                        name: node.name,
                        x: column * COLUMN_WIDTH,
                        y,
                        width: BLOCK_WIDTH,
                        height: BLOCK_HEIGHT,
                    },
                });
                const descendants = children.get(node.id) ?? [];
                for (let index = descendants.length - 1; index >= 0; index -= 1) {
                    stack.push({id: descendants[index], depth: next.depth + 1, branchId});
                }
            }
        }
        column += 1;
    }

    const width = (column - 1) * COLUMN_WIDTH + BLOCK_WIDTH + BAND_PADDING - BAND_LEFT;
    const bands = new Map<string, Band>();
    let y = 0;
    for (const band of new Set([...bandOrder, ...maxHeightByBand.keys()])) {
        const contentHeight = maxHeightByBand.get(band);
        if (contentHeight === undefined) {
            continue;
        }
        const height = contentHeight + 2 * BAND_PADDING;
        bands.set(band, {band, rect: {x: BAND_LEFT, y, width, height}});
        y += height + BAND_GAP;
    }
    for (const {block, band} of placed.values()) {
        block.y += (bands.get(band)?.rect.y ?? 0) + BAND_PADDING;
    }

    const connections = edges.map((edge) => {
        const dependency = edge.kind !== "hierarchy";
        const kind = edge.kind;
        const source = placed.get(edge.source);
        const target = placed.get(edge.target);
        return {
            id: edge.id,
            sourceBlockId: edge.source,
            targetBlockId: edge.target,
            dashed: dependency,
            points:
                !dependency && source && target
                    ? hierarchyRoute(source, target, bands.get(target.band)?.rect.y ?? 0)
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
        bands: [...bands.values()],
        bounds: {x: BAND_LEFT, y: 0, width, height: Math.max(0, y - BAND_GAP)},
    };
}
