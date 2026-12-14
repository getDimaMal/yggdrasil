import {describe, expect, it} from "vitest";

import {defaultFilters, filterGraph, getNodeDetails, indexNodes} from "@/features/knowledge-graph";

import {toDetailsViewData, toGraphData} from "./atlas.adapter";

import type {MapData, MapNode} from "@/features/knowledge-graph";

function node(id: string, domain: string, type: string, level: string): MapNode {
    return {id, name: id, domain, type, level, description: "", externalCodes: []};
}

function createMap(): MapData {
    return {
        metadata: {schemaVersion: 1, source: "integration-fixture", isMock: true},
        nodes: [
            node("math", "Mathematics", "domain", ""),
            node("linear", "Mathematics", "discipline", "Bachelor"),
            node("vectors", "Mathematics", "topic", "Bachelor"),
            node("motion", "Physics", "topic", "Foundation"),
        ],
        edges: [
            {id: "contains-linear", source: "math", target: "linear", type: "contains"},
            {id: "contains-vectors", source: "linear", target: "vectors", type: "contains"},
            {id: "prerequisite-motion", source: "motion", target: "vectors", type: "prerequisite"},
            {id: "prerequisite-linear", source: "linear", target: "vectors", type: "prerequisite"},
        ],
    };
}

describe("toGraphData", () => {
    it("converts the filtered domain graph into presentation-only nodes and edges", () => {
        const map = createMap();
        const index = indexNodes(map.nodes);
        const result = filterGraph(map, {...defaultFilters, domain: "Mathematics"});
        const graph = toGraphData(result.nodes, result.edges, index);

        expect(graph.nodes.map(({id, kind}) => [id, kind])).toEqual([
            ["math", "root"],
            ["linear", "branch"],
            ["vectors", "node"],
        ]);
        expect(graph.edges.map(({id, kind}) => [id, kind])).toEqual([
            ["contains-linear", "hierarchy"],
            ["contains-vectors", "hierarchy"],
            ["prerequisite-linear", "dependency"],
        ]);

        const all = toGraphData(map.nodes, map.edges, index);
        expect(all.edges.find(({id}) => id === "prerequisite-motion")?.kind).toBe(
            "crossGroupDependency",
        );
    });
});

describe("toDetailsViewData", () => {
    it("retains details for a filtered-out selection and labels relations from the full map", () => {
        const map = createMap();
        const index = indexNodes(map.nodes);
        const result = filterGraph(map, {...defaultFilters, domain: "Physics"});
        const details = toDetailsViewData(
            getNodeDetails(index.get("vectors"), index, map.edges, result.visibleIds),
        );

        expect(details).toMatchObject({
            id: "vectors",
            outsideSelection: true,
            related: [
                {id: "linear", relation: "Родитель"},
                {id: "motion", relation: "Предварительное знание"},
                {id: "linear", relation: "Предварительное знание"},
            ],
        });
        expect(details?.facts).toContainEqual({label: "Внешние коды", value: "—"});
        expect(toDetailsViewData(undefined)).toBeUndefined();
    });
});
