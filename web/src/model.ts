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
    type: 'contains' | 'prerequisite';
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

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isNode(value: unknown): value is MapNode {
    return isRecord(value) &&
        ['id', 'name', 'domain', 'level', 'type', 'description'].every(
            (field) => typeof value[field] === 'string',
        ) &&
        Array.isArray(value.externalCodes) &&
        value.externalCodes.every((code: unknown) => typeof code === 'string');
}

function isEdge(value: unknown): value is MapEdge {
    return isRecord(value) &&
        typeof value.id === 'string' &&
        typeof value.source === 'string' &&
        typeof value.target === 'string' &&
        (value.type === 'contains' || value.type === 'prerequisite');
}

export async function loadMap(url: string, signal: AbortSignal): Promise<MapData> {
    const response = await fetch(url, {signal});
    if (!response.ok) {
        throw new Error(`Файл карты недоступен (HTTP ${response.status}).`);
    }

    let value: unknown;
    try {
        value = await response.json();
    } catch (error) {
        if (error instanceof SyntaxError) {
            throw new Error('Файл карты содержит некорректный JSON.');
        }
        throw error;
    }

    if (!isRecord(value) || !isRecord(value.metadata) ||
        value.metadata.schemaVersion !== 1 ||
        typeof value.metadata.source !== 'string' ||
        typeof value.metadata.isMock !== 'boolean' ||
        !Array.isArray(value.nodes) || !value.nodes.every(isNode) ||
        !Array.isArray(value.edges) || !value.edges.every(isEdge)) {
        throw new Error('Файл карты не соответствует схеме Yggdrasil версии 1.');
    }

    const nodeIds = new Set(value.nodes.map((node) => node.id));
    const edgeIds = new Set(value.edges.map((edge) => edge.id));
    if (nodeIds.size !== value.nodes.length || edgeIds.size !== value.edges.length ||
        value.edges.some((edge) => !nodeIds.has(edge.source) || !nodeIds.has(edge.target))) {
        throw new Error('В файле карты есть повторяющиеся ID или связи с отсутствующими узлами.');
    }

    return {
        metadata: {
            schemaVersion: 1,
            source: value.metadata.source,
            isMock: value.metadata.isMock,
        },
        nodes: value.nodes,
        edges: value.edges,
    };
}

export function filterMap({nodes, edges}: MapData, filters: Filters) {
    const query = filters.search.trim().toLocaleLowerCase('ru');
    const visibleNodes = nodes.filter((node) =>
        (filters.domain === null || node.domain === filters.domain) &&
        (filters.level === null || node.level === filters.level) &&
        (node.name.toLocaleLowerCase('ru').includes(query) ||
            node.id.toLocaleLowerCase('ru').includes(query)),
    );
    const visibleIds = new Set(visibleNodes.map((node) => node.id));
    const visibleEdges = edges.filter(
        (edge) => visibleIds.has(edge.source) && visibleIds.has(edge.target),
    );

    return {nodes: visibleNodes, edges: visibleEdges, visibleIds};
}
