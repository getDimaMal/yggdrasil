import {describe, expect, it} from "vitest";

import {blockConnectionPoint, toGraphEntities} from "./graph.adapter";

import type {GraphEdge, GraphNode} from "./graphView.model";

const nodes: GraphNode[] = [
    {id: "root", name: "Root", group: "A", band: "", kind: "root"},
    {id: "branch", name: "Branch", group: "A", band: "Bachelor", kind: "branch"},
    {id: "topic", name: "Topic", group: "A", band: "Bachelor", kind: "node"},
    {id: "other", name: "Other", group: "B", band: "Foundation", kind: "node"},
];
const edges: GraphEdge[] = [
    {id: "root-branch", source: "root", target: "branch", kind: "hierarchy"},
    {id: "branch-topic", source: "branch", target: "topic", kind: "hierarchy"},
    {id: "other-topic", source: "other", target: "topic", kind: "crossGroupDependency"},
];

describe("toGraphEntities", () => {
    it("positions nodes by group and ordered level bands", () => {
        const result = toGraphEntities(nodes, edges, ["", "Foundation", "Bachelor"]);
        const byId = new Map(result.blocks.map((block) => [block.id, block]));

        expect(result.bands.map(({band}) => band)).toEqual(["", "Foundation", "Bachelor"]);
        expect(byId.get("root")?.x).toBe(byId.get("branch")?.x);
        expect(byId.get("other")!.x).toBeGreaterThan(byId.get("root")!.x);
        expect(byId.get("topic")!.y).toBeGreaterThan(byId.get("branch")!.y);
        expect(result.bounds.height).toBeGreaterThan(0);
    });

    it("routes hierarchy orthogonally and leaves dependency edges dashed", () => {
        const result = toGraphEntities(nodes, edges, ["", "Foundation", "Bachelor"]);
        const hierarchy = result.connections.filter(({dashed}) => !dashed);

        for (const edge of hierarchy) {
            const points = edge.points ?? [];
            expect(points.length).toBeGreaterThan(2);
            expect(
                points
                    .slice(1)
                    .every(
                        (point, index) =>
                            point.x === points[index].x || point.y === points[index].y,
                    ),
            ).toBe(true);
        }
        expect(result.connections.find(({id}) => id === "other-topic")).toMatchObject({
            dashed: true,
            sourceBlockId: "other",
            targetBlockId: "topic",
        });
    });

    it("places each node once even when the hierarchy has no root", () => {
        const result = toGraphEntities(
            nodes.slice(1, 3),
            [edges[1], {id: "cycle", source: "topic", target: "branch", kind: "hierarchy"}],
            ["Bachelor"],
        );

        expect(result.blocks.map(({id}) => id)).toEqual(["branch", "topic"]);
    });

    it("returns no blocks, bands or connections for an empty selection", () => {
        const result = toGraphEntities([], [], ["Bachelor"]);

        expect(result.blocks).toEqual([]);
        expect(result.bands).toEqual([]);
        expect(result.connections).toEqual([]);
    });
});

describe("blockConnectionPoint", () => {
    it("places incoming and outgoing anchors at different heights", () => {
        const block = {x: 10, y: 20, height: 40};

        expect(blockConnectionPoint(block, "in")).toEqual({x: 10, y: 40});
        expect(blockConnectionPoint(block, "out")).toEqual({x: 10, y: 50});
    });
});
