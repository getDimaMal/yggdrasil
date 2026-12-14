/**
 * Representative TypeScript and TSX code style for Yggdrasil.
 *
 * Adapted from the Atlas domain model, graph queries, loader, graph adapter,
 * components and tests. The examples illustrate the web tool configuration;
 * they are not production code and are not discovered as executable tests.
 */

// A01 — grouped external, type-only and local style imports.
import {useEffect, useMemo, useState} from "react";
import {BlockConnection, MultipointConnection} from "@gravity-ui/graph";
import {Button, Label, Loader, Select, Text, TextInput} from "@gravity-ui/uikit";
import {afterEach, describe, expect, it, vi} from "vitest";

import type {Dispatch, SetStateAction} from "react";
import type {ColumnDef} from "@gravity-ui/table/tanstack";

import styles from "./StylesExample.module.scss";

// A02 — interfaces, union types and typed configuration (knowledgeGraph.model.ts).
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

export interface DetailsViewData {
    id: string;
    name: string;
    description: string;
    outsideSelection: boolean;
    facts: {label: string; value: string}[];
    related: {edgeId: string; id: string; name: string; relation: string}[];
}

type LoadState =
    | {status: "loading"}
    | {status: "ready"; map: MapData}
    | {status: "error"; message: string};

// A03 — compact objects, destructured arguments, callbacks and collections (filterGraph.ts).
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

// A04 — maps, sets, early returns, multiline calls and bounded nesting (graphQueries.ts).
export function indexNodes(nodes: MapNode[]) {
    return new Map(nodes.map((node) => [node.id, node]));
}

export type NodeRelation = "child" | "parent" | "dependent" | "prerequisite";

export function getNodeDetails(
    node: MapNode | undefined,
    nodesById: Map<string, MapNode>,
    edges: MapEdge[],
    visibleIds: Set<string>,
) {
    if (!node) {
        return undefined;
    }

    const related = edges.flatMap((edge) => {
        if (edge.source !== node.id && edge.target !== node.id) {
            return [];
        }

        const outgoing = edge.source === node.id;
        const other = nodesById.get(outgoing ? edge.target : edge.source);
        const relation: NodeRelation =
            edge.type === "contains"
                ? outgoing
                    ? "child"
                    : "parent"
                : outgoing
                  ? "dependent"
                  : "prerequisite";

        return other ? [{edgeId: edge.id, node: other, relation}] : [];
    });

    return {node, related, outsideSelection: !visibleIds.has(node.id)};
}

export function getGraphFocus(selectedId: string, edges: MapEdge[]) {
    const nodeIds = new Set([selectedId]);
    const edgeIds = new Set<string>();
    const hierarchy = {source: new Map<string, MapEdge[]>(), target: new Map<string, MapEdge[]>()};
    const directions = ["source", "target"] as const;

    for (const edge of edges) {
        if (edge.type === "contains") {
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
        const otherEnd = direction === "source" ? "target" : "source";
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

// A05 — type guards, asynchronous loading and error handling (loadGraph.ts).
function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNode(value: unknown): value is MapNode {
    return (
        isRecord(value) &&
        ["id", "name", "domain", "level", "type", "description"].every(
            (field) => typeof value[field] === "string",
        ) &&
        Array.isArray(value.externalCodes) &&
        value.externalCodes.every((code: unknown) => typeof code === "string")
    );
}

function isEdge(value: unknown): value is MapEdge {
    return (
        isRecord(value) &&
        typeof value.id === "string" &&
        typeof value.source === "string" &&
        typeof value.target === "string" &&
        (value.type === "contains" || value.type === "prerequisite")
    );
}

export async function loadGraph(url: string, signal: AbortSignal): Promise<MapData> {
    const response = await fetch(url, {signal});
    if (!response.ok) {
        throw new Error(`Файл карты недоступен (HTTP ${response.status}).`);
    }

    let value: unknown;
    try {
        value = await response.json();
    } catch (error) {
        if (error instanceof SyntaxError) {
            throw new Error("Файл карты содержит некорректный JSON.");
        }
        throw error;
    }

    if (
        !isRecord(value) ||
        !isRecord(value.metadata) ||
        value.metadata.schemaVersion !== 1 ||
        typeof value.metadata.source !== "string" ||
        typeof value.metadata.isMock !== "boolean" ||
        !Array.isArray(value.nodes) ||
        !value.nodes.every(isNode) ||
        !Array.isArray(value.edges) ||
        !value.edges.every(isEdge)
    ) {
        throw new Error("Файл карты не соответствует схеме Yggdrasil версии 1.");
    }

    const nodeIds = new Set(value.nodes.map((node) => node.id));
    const edgeIds = new Set(value.edges.map((edge) => edge.id));
    if (
        nodeIds.size !== value.nodes.length ||
        edgeIds.size !== value.edges.length ||
        value.edges.some((edge) => !nodeIds.has(edge.source) || !nodeIds.has(edge.target))
    ) {
        throw new Error("В файле карты есть повторяющиеся ID или связи с отсутствующими узлами.");
    }

    return {
        metadata: {schemaVersion: 1, source: value.metadata.source, isMock: value.metadata.isMock},
        nodes: value.nodes,
        edges: value.edges,
    };
}

// A06 — generic types, typed callbacks, JSX cell renderers and adapters (atlas.adapter.tsx).
const collator = new Intl.Collator("ru", {numeric: true});

export const defaultNodeColumn: Partial<ColumnDef<MapNode>> = {
    sortingFn: (left, right, column) =>
        collator.compare(left.getValue<string>(column), right.getValue<string>(column)),
};

export function getNodeId(node: MapNode) {
    return node.id;
}

export function createNodeColumns(
    selectedId: string | null,
    onSelect: (id: string) => void,
): ColumnDef<MapNode>[] {
    return [
        {accessorKey: "id", header: "ID", size: 108},
        {
            accessorKey: "name",
            header: "Название",
            size: 280,
            cell: ({row}) => (
                <Button
                    size="s"
                    view="flat"
                    selected={row.id === selectedId}
                    onClick={(event) => {
                        event.stopPropagation();
                        onSelect(row.id);
                    }}
                >
                    {row.original.name}
                </Button>
            ),
        },
        {accessorKey: "domain", header: "Область"},
        {accessorKey: "level", header: "Уровень", cell: ({row}) => row.original.level || "—"},
        {accessorKey: "type", header: "Тип"},
    ];
}

const relationLabels: Record<NodeRelation, string> = {
    child: "Содержит",
    parent: "Родитель",
    dependent: "Нужно для",
    prerequisite: "Предварительное знание",
};

export function toDetailsViewData(
    data: ReturnType<typeof getNodeDetails>,
): DetailsViewData | undefined {
    if (!data) {
        return undefined;
    }

    const {node, related, outsideSelection} = data;
    return {
        id: node.id,
        name: node.name,
        description: node.description,
        outsideSelection,
        facts: [
            {label: "Область", value: node.domain},
            {label: "Уровень", value: node.level || "—"},
            {label: "Тип", value: node.type},
            {label: "Внешние коды", value: node.externalCodes.join(", ") || "—"},
        ],
        related: related.map(({edgeId, node: neighbor, relation}) => ({
            edgeId,
            id: neighbor.id,
            name: neighbor.name,
            relation: relationLabels[relation],
        })),
    };
}

// A07 — inheritance, override methods and return contracts (GraphView.tsx).
export class GraphConnection extends MultipointConnection {
    override createArrowPath() {
        // Dependency edges use the default Bezier path and its arrow.
        return this.getPoints().length === 0
            ? BlockConnection.prototype.createArrowPath.call(this)
            : super.createArrowPath();
    }

    override styleArrow(ctx: CanvasRenderingContext2D): {type: "stroke"} {
        this.setRenderStyles(ctx, this.state, false);
        ctx.setLineDash([]);
        return {type: "stroke"};
    }
}

// A08 — typed component props, controlled inputs, callbacks and CSS Modules (GraphFilters.tsx).
interface GraphFiltersProps {
    filters: Filters;
    domains: string[];
    levels: string[];
    onChange: Dispatch<SetStateAction<Filters>>;
}

export function GraphFilters({filters, domains, levels, onChange}: GraphFiltersProps) {
    const hasFilters = Boolean(filters.search || filters.domain !== null || filters.level !== null);

    return (
        <div className={styles.root} role="group" aria-label="Фильтры карты">
            <div className={styles.field}>
                <label htmlFor="map-search">Поиск</label>
                <TextInput
                    id="map-search"
                    size="l"
                    type="search"
                    hasClear
                    placeholder="Название или ID"
                    value={filters.search}
                    onUpdate={(search) => onChange((current) => ({...current, search}))}
                />
            </div>
            <div className={styles.field}>
                <label htmlFor="map-domain">Область</label>
                <Select
                    id="map-domain"
                    aria-label="Область"
                    size="l"
                    width="max"
                    hasClear
                    placeholder="Все области"
                    options={domains.map((domain) => ({value: domain, content: domain}))}
                    value={filters.domain === null ? [] : [filters.domain]}
                    onUpdate={([domain]) =>
                        onChange((current) => ({...current, domain: domain ?? null}))
                    }
                />
            </div>
            <div className={styles.field}>
                <label htmlFor="map-level">Уровень</label>
                <Select
                    id="map-level"
                    aria-label="Уровень"
                    size="l"
                    width="max"
                    hasClear
                    placeholder="Все уровни"
                    options={levels.map((level) => ({
                        value: level,
                        content: level || "Без уровня",
                    }))}
                    value={filters.level === null ? [] : [filters.level]}
                    onUpdate={([level]) =>
                        onChange((current) => ({...current, level: level ?? null}))
                    }
                />
            </div>
            <Button
                size="l"
                view="flat"
                disabled={!hasFilters}
                onClick={() => onChange(defaultFilters)}
            >
                Сбросить
            </Button>
        </div>
    );
}

// A09 — hooks, memoized derived state, conditional JSX and component composition (AtlasPage.tsx).
function AtlasContent({map}: {map: MapData}) {
    const [filters, setFilters] = useState(defaultFilters);
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const visible = useMemo(() => filterGraph(map, filters), [map, filters]);
    const nodesById = useMemo(() => indexNodes(map.nodes), [map]);
    const filterOptions = useMemo(() => getFilterOptions(map), [map]);
    const details = useMemo(
        () =>
            toDetailsViewData(
                getNodeDetails(
                    selectedId === null ? undefined : nodesById.get(selectedId),
                    nodesById,
                    map.edges,
                    visible.visibleIds,
                ),
            ),
        [selectedId, nodesById, map.edges, visible.visibleIds],
    );

    return (
        <section className={styles.root} aria-label="Карта знаний">
            <GraphFilters filters={filters} {...filterOptions} onChange={setFilters} />
            <Text as="h2" variant="header-2">
                Карта знаний
            </Text>
            <div role="status">
                <span>
                    Узлы {visible.nodes.length} из {map.nodes.length}
                </span>
                <span>
                    Связи {visible.edges.length} из {map.edges.length}
                </span>
            </div>
            {visible.nodes.length === 0 ? (
                <Text color="secondary">Узлы не найдены.</Text>
            ) : (
                <ul>
                    {visible.nodes.map(({id, name}) => (
                        <li
                            key={id}
                            className={id === selectedId ? styles.selected : styles.itemLabel}
                        >
                            <Button
                                view="flat"
                                selected={id === selectedId}
                                onClick={() => setSelectedId(id)}
                            >
                                {name}
                            </Button>
                        </li>
                    ))}
                </ul>
            )}
            {details && (
                <aside aria-label="Карточка узла">
                    <Text as="h3" variant="header-1">
                        {details.name}
                    </Text>
                    {details.outsideSelection && <Label theme="warning">Вне текущей выборки</Label>}
                    <dl>
                        {details.facts.map(({label, value}) => (
                            <Fact key={label} label={label} value={value} />
                        ))}
                    </dl>
                    <Button view="flat" onClick={() => setSelectedId(null)}>
                        Закрыть
                    </Button>
                </aside>
            )}
        </section>
    );
}

function Fact({label, value}: {label: string; value: string}) {
    return (
        <>
            <dt>{label}</dt>
            <dd>{value}</dd>
        </>
    );
}

export function AtlasExample({mapUrl}: {mapUrl: string}) {
    const [state, setState] = useState<LoadState>({status: "loading"});
    const [attempt, setAttempt] = useState(0);

    useEffect(() => {
        const controller = new AbortController();
        loadGraph(mapUrl, controller.signal).then(
            (map) => setState({status: "ready", map}),
            (error: unknown) => {
                if (controller.signal.aborted) {
                    return;
                }

                const message = error instanceof Error ? error.message : "Повторите загрузку.";
                setState({status: "error", message});
            },
        );

        return () => controller.abort();
    }, [mapUrl, attempt]);

    if (state.status === "loading") {
        return <Loader aria-label="Загрузка карты" />;
    }

    if (state.status === "error") {
        return (
            <div role="alert">
                <Text>{state.message}</Text>
                <Button
                    onClick={() => {
                        setState({status: "loading"});
                        setAttempt((current) => current + 1);
                    }}
                >
                    Повторить
                </Button>
            </div>
        );
    }

    return <AtlasContent map={state.map} />;
}

// A10 — typed fixtures, entity-based suites, parameterized tests and mocks (knowledgeGraph/tests).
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

afterEach(() => {
    vi.unstubAllGlobals();
});

describe("filterGraph", () => {
    it.each(["Mathematics", "Physics"])("keeps nodes in %s", (domain) => {
        const map = createGraphFixture();
        const result = filterGraph(map, {...defaultFilters, domain});

        expect(result.nodes.every((node) => node.domain === domain)).toBe(true);
        expect(
            result.edges.every(
                (edge) => result.visibleIds.has(edge.source) && result.visibleIds.has(edge.target),
            ),
        ).toBe(true);
    });
});

describe("loadGraph", () => {
    it("loads a valid map and forwards the abort signal", async () => {
        const map = createGraphFixture();
        const url = "/test-map.json";
        const signal = new AbortController().signal;
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(map)));
        vi.stubGlobal("fetch", fetchMock);

        await expect(loadGraph(url, signal)).resolves.toEqual(map);
        expect(fetchMock).toHaveBeenCalledExactlyOnceWith(url, {signal});
    });
});
