import type {MapData, MapEdge, MapNode} from "../knowledgeGraph.model";

function node(id: string, name: string, domain: string, level: string, type = "topic"): MapNode {
    return {id, name, domain, level, type, description: "", externalCodes: []};
}

function edge(
    id: string,
    source: string,
    target: string,
    type: MapEdge["type"] = "contains",
): MapEdge {
    return {id, source, target, type};
}

export function createGraphFixture(): MapData {
    return {
        metadata: {schemaVersion: 1, source: "unit-fixture", isMock: true},
        nodes: [
            node("math", "Математика", "Mathematics", "", "domain"),
            node("linear", "Линейная алгебра", "Mathematics", "Bachelor", "discipline"),
            node("vectors", "Векторы", "Mathematics", "Bachelor"),
            node("eigen", "Собственные значения", "Mathematics", "Bachelor"),
            node("spectral", "Спектральное разложение", "Mathematics", "Master"),
            node("physics", "Физика", "Physics", "", "domain"),
            node("motion", "Движение", "Physics", "Foundation"),
            node("states", "Состояния", "Physics", "Bachelor"),
        ],
        edges: [
            edge("math-linear", "math", "linear"),
            edge("linear-vectors", "linear", "vectors"),
            edge("linear-eigen", "linear", "eigen"),
            edge("eigen-spectral", "eigen", "spectral"),
            edge("physics-motion", "physics", "motion"),
            edge("physics-states", "physics", "states"),
            edge("motion-eigen", "motion", "eigen", "prerequisite"),
            edge("eigen-states", "eigen", "states", "prerequisite"),
        ],
    };
}
