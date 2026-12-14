import type {Filters, MapData} from "./knowledgeGraph.model";

export const defaultFilters: Filters = {search: "", domain: null, level: null};

export function getFilterOptions(map: MapData) {
    return {
        domains: [...new Set(map.nodes.map((node) => node.domain))].sort((a, b) =>
            a.localeCompare(b, "ru"),
        ),
        levels: [...new Set(map.nodes.map((node) => node.level))],
    };
}

export function filterGraph({nodes, edges}: MapData, filters: Filters) {
    const query = filters.search.trim().toLocaleLowerCase("ru");
    const visibleNodes = nodes.filter(
        (node) =>
            (filters.domain === null || node.domain === filters.domain) &&
            (filters.level === null || node.level === filters.level) &&
            (node.name.toLocaleLowerCase("ru").includes(query) ||
                node.id.toLocaleLowerCase("ru").includes(query)),
    );
    const visibleIds = new Set(visibleNodes.map((node) => node.id));
    const visibleEdges = edges.filter(
        (edge) => visibleIds.has(edge.source) && visibleIds.has(edge.target),
    );

    return {nodes: visibleNodes, edges: visibleEdges, visibleIds};
}
