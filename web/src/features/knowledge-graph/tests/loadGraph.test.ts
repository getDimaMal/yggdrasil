import {afterEach, describe, expect, it, vi} from "vitest";

import {loadGraph} from "../loadGraph";
import {createGraphFixture} from "./knowledgeGraph.fixture";

const url = "/test-map.json";

function respond(body: unknown) {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body))));
}

afterEach(() => {
    vi.unstubAllGlobals();
});

describe("loadGraph", () => {
    it("loads a valid map and forwards the abort signal", async () => {
        const map = createGraphFixture();
        const signal = new AbortController().signal;
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(map)));
        vi.stubGlobal("fetch", fetchMock);

        await expect(loadGraph(url, signal)).resolves.toEqual(map);
        expect(fetchMock).toHaveBeenCalledExactlyOnceWith(url, {signal});
    });

    it("accepts a valid empty map", async () => {
        const map = {...createGraphFixture(), nodes: [], edges: []};
        respond(map);

        await expect(loadGraph(url, new AbortController().signal)).resolves.toEqual(map);
    });

    it("rejects an unsuccessful HTTP response", async () => {
        vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, {status: 503})));

        await expect(loadGraph(url, new AbortController().signal)).rejects.toThrow("HTTP 503");
    });

    it("rejects malformed JSON", async () => {
        vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{broken")));

        await expect(loadGraph(url, new AbortController().signal)).rejects.toThrow(
            "некорректный JSON",
        );
    });

    it.each([
        {label: "null document", invalid: null},
        {
            label: "unsupported schema",
            invalid: {...createGraphFixture(), metadata: {schemaVersion: 2}},
        },
        {
            label: "invalid node",
            invalid: {...createGraphFixture(), nodes: [{id: "missing-fields"}]},
        },
        {
            label: "invalid edge",
            invalid: {
                ...createGraphFixture(),
                edges: [{id: "x", source: "math", target: "linear", type: "unknown"}],
            },
        },
    ])("rejects $label", async ({invalid}) => {
        respond(invalid);

        await expect(loadGraph(url, new AbortController().signal)).rejects.toThrow(
            "не соответствует схеме",
        );
    });

    it.each(["node", "edge"] as const)("rejects duplicate %s IDs", async (kind) => {
        const map = createGraphFixture();
        if (kind === "node") {
            map.nodes.push(map.nodes[0]);
        } else {
            map.edges.push(map.edges[0]);
        }
        respond(map);

        await expect(loadGraph(url, new AbortController().signal)).rejects.toThrow(
            "повторяющиеся ID",
        );
    });

    it("rejects edges referencing absent nodes", async () => {
        const map = createGraphFixture();
        map.edges[0] = {...map.edges[0], target: "absent"};
        respond(map);

        await expect(loadGraph(url, new AbortController().signal)).rejects.toThrow(
            "отсутствующими узлами",
        );
    });

    it("propagates an aborted request without replacing the error", async () => {
        const controller = new AbortController();
        const error = new DOMException("Aborted", "AbortError");
        controller.abort();
        vi.stubGlobal("fetch", vi.fn().mockRejectedValue(error));

        await expect(loadGraph(url, controller.signal)).rejects.toBe(error);
    });

    it("propagates network errors", async () => {
        const error = new TypeError("Network unavailable");
        vi.stubGlobal("fetch", vi.fn().mockRejectedValue(error));

        await expect(loadGraph(url, new AbortController().signal)).rejects.toBe(error);
    });
});
