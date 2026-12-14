import {describe, expect, it} from "vitest";

import {getGraphFocus, getNodeDetails, indexNodes} from "../graphQueries";
import {createGraphFixture} from "./knowledgeGraph.fixture";

describe("indexNodes", () => {
    it("indexes each original node by ID", () => {
        const {nodes} = createGraphFixture();
        const index = indexNodes(nodes);

        expect(index.size).toBe(nodes.length);
        expect(index.get("eigen")).toBe(nodes.find(({id}) => id === "eigen"));
        expect(index.get("absent")).toBeUndefined();
    });
});

describe("getNodeDetails", () => {
    it("returns directed relations and selection visibility", () => {
        const {nodes, edges} = createGraphFixture();
        const index = indexNodes(nodes);
        const result = getNodeDetails(index.get("eigen"), index, edges, new Set(["eigen"]));

        expect(result?.outsideSelection).toBe(false);
        expect(result?.related.map(({node, relation}) => [node.id, relation])).toEqual([
            ["linear", "parent"],
            ["spectral", "child"],
            ["motion", "prerequisite"],
            ["states", "dependent"],
        ]);
    });

    it("retains the selected node outside the filter", () => {
        const {nodes, edges} = createGraphFixture();
        const index = indexNodes(nodes);

        expect(getNodeDetails(index.get("eigen"), index, edges, new Set())?.outsideSelection).toBe(
            true,
        );
        expect(getNodeDetails(undefined, index, edges, new Set())).toBeUndefined();
    });
});

describe("getGraphFocus", () => {
    it("follows ancestors, descendants and direct prerequisites without including siblings or dependents", () => {
        const {edges} = createGraphFixture();
        const result = getGraphFocus("eigen", edges);

        expect(result.nodeIds).toEqual(new Set(["eigen", "math", "linear", "spectral", "motion"]));
        expect(result.edgeIds).toEqual(
            new Set(["math-linear", "linear-eigen", "eigen-spectral", "motion-eigen"]),
        );
    });

    it("terminates on cyclic hierarchy edges", () => {
        const result = getGraphFocus("a", [
            {id: "ab", type: "contains", source: "a", target: "b"},
            {id: "ba", type: "contains", source: "b", target: "a"},
        ]);

        expect(result.nodeIds).toEqual(new Set(["a", "b"]));
        expect(result.edgeIds).toEqual(new Set(["ab", "ba"]));
    });

    it("handles isolated nodes", () => {
        expect(getGraphFocus("isolated", [])).toEqual({
            nodeIds: new Set(["isolated"]),
            edgeIds: new Set(),
        });
    });
});
