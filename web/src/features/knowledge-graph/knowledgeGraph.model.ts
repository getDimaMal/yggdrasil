export interface MapNode {
    id: string;
    name: string;
    domain: string;
    level: string;
    type: string;
    description: string;
    externalCodes: string[];
}

export interface MapEdge {
    id: string;
    source: string;
    target: string;
    type: "contains" | "prerequisite";
}

export interface MapData {
    metadata: {schemaVersion: 1; source: string; isMock: boolean};
    nodes: MapNode[];
    edges: MapEdge[];
}

export interface Filters {
    search: string;
    domain: string | null;
    level: string | null;
}
