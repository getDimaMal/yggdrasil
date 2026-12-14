import {lazy, Suspense, useEffect, useMemo, useState} from "react";
import {Alert, Label, Loader, SegmentedRadioGroup, Text} from "@gravity-ui/uikit";

import {DetailsView} from "@/features/details-view";
import {
    defaultFilters,
    filterGraph,
    getFilterOptions,
    getGraphFocus,
    getNodeDetails,
    GraphFilters,
    indexNodes,
    loadGraph,
} from "@/features/knowledge-graph";
import {TableView} from "@/features/table-view";

import mapUrl from "../../../../knowledge/graph.json?url&no-inline";
import {
    createNodeColumns,
    defaultNodeColumn,
    getNodeId,
    graphPresentation,
    toDetailsViewData,
    toGraphData,
} from "./atlas.adapter";

import type {MapData} from "@/features/knowledge-graph";

import styles from "./AtlasPage.module.scss";

const GraphView = lazy(async () => {
    const {GraphView: View} = await import("@/features/graph-view");
    return {default: View};
});

type View = "graph" | "table";
type LoadState =
    | {status: "loading"}
    | {status: "ready"; map: MapData}
    | {status: "error"; message: string};

function AtlasContent({map}: {map: MapData}) {
    const [view, setView] = useState<View>("graph");
    const [filters, setFilters] = useState(defaultFilters);
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const visible = useMemo(() => filterGraph(map, filters), [map, filters]);
    const nodesById = useMemo(() => indexNodes(map.nodes), [map]);
    const filterOptions = useMemo(() => getFilterOptions(map), [map]);
    const graphData = useMemo(
        () => toGraphData(visible.nodes, visible.edges, nodesById),
        [visible, nodesById],
    );
    const focus = useMemo(
        () =>
            selectedId !== null && visible.visibleIds.has(selectedId)
                ? getGraphFocus(selectedId, visible.edges)
                : null,
        [selectedId, visible],
    );
    const columns = useMemo(() => createNodeColumns(selectedId, setSelectedId), [selectedId]);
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
        <>
            <div className={styles.heading}>
                <div>
                    <Text as="h2" variant="header-2">
                        Карта знаний
                    </Text>
                    <div className={styles.counts} role="status">
                        <span>
                            Узлы {visible.nodes.length} из {map.nodes.length}
                        </span>
                        <span>
                            Связи {visible.edges.length} из {map.edges.length}
                        </span>
                    </div>
                </div>
                <SegmentedRadioGroup<View>
                    aria-label="Представление карты"
                    size="l"
                    value={view}
                    onUpdate={setView}
                    options={[
                        {value: "graph", content: "Граф"},
                        {value: "table", content: "Таблица"},
                    ]}
                />
            </div>
            <GraphFilters filters={filters} {...filterOptions} onChange={setFilters} />
            <div className={styles.layout}>
                <section
                    className={styles.mapView}
                    aria-label={view === "graph" ? "Граф" : "Таблица"}
                >
                    {visible.nodes.length === 0 ? (
                        <div className={styles.emptyState}>
                            <Text as="h3" variant="subheader-3">
                                Узлы не найдены
                            </Text>
                            <Text as="p" variant="body-2" color="secondary">
                                Измените запрос или сбросьте фильтры.
                            </Text>
                        </div>
                    ) : view === "graph" ? (
                        <Suspense
                            fallback={
                                <div className={styles.emptyState}>
                                    <Loader aria-label="Загрузка графа" />
                                </div>
                            }
                        >
                            <GraphView
                                {...graphData}
                                selectedId={selectedId}
                                selectionFocus={focus}
                                presentation={graphPresentation}
                                onSelect={setSelectedId}
                            />
                        </Suspense>
                    ) : (
                        <TableView
                            rows={visible.nodes}
                            columns={columns}
                            defaultColumn={defaultNodeColumn}
                            getRowId={getNodeId}
                            ariaLabel="Узлы академической карты"
                            selectedId={selectedId}
                            onSelect={setSelectedId}
                        />
                    )}
                </section>
                <DetailsView data={details} onSelect={setSelectedId} />
            </div>
        </>
    );
}

export function AtlasPage() {
    const [state, setState] = useState<LoadState>({status: "loading"});
    const [attempt, setAttempt] = useState(0);

    useEffect(() => {
        const controller = new AbortController();
        loadGraph(mapUrl, controller.signal).then(
            (map) => setState({status: "ready", map}),
            (error: unknown) => {
                if (!controller.signal.aborted) {
                    const message =
                        error instanceof TypeError
                            ? "Проверьте подключение и повторите загрузку."
                            : error instanceof Error
                              ? error.message
                              : "Повторите загрузку.";
                    setState({status: "error", message});
                }
            },
        );
        return () => controller.abort();
    }, [attempt]);

    return (
        <>
            <header className={styles.header}>
                <div className={[styles.container, styles.headerContent].join(" ")}>
                    <div>
                        <Text as="h1" variant="header-2" className={styles.brand}>
                            Yggdrasil
                        </Text>
                        <Text variant="body-1" color="secondary">
                            Академический атлас
                        </Text>
                    </div>
                    {state.status === "ready" && state.map.metadata.isMock && (
                        <Label theme="warning" size="m">
                            Demo / Mock data
                        </Label>
                    )}
                </div>
            </header>
            <main className={[styles.container, styles.main].join(" ")}>
                {state.status === "loading" && (
                    <div className={styles.loadingState} role="status">
                        <Loader />
                        <Text as="p" color="secondary">
                            Загрузка карты…
                        </Text>
                    </div>
                )}
                {state.status === "error" && (
                    <Alert
                        theme="danger"
                        title="Не удалось загрузить карту"
                        message={state.message}
                        actions={[
                            {
                                text: "Повторить",
                                handler: () => {
                                    setState({status: "loading"});
                                    setAttempt((current) => current + 1);
                                },
                            },
                        ]}
                    />
                )}
                {state.status === "ready" && <AtlasContent map={state.map} />}
            </main>
        </>
    );
}
