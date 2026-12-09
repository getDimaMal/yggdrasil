import {lazy, Suspense, useEffect, useMemo, useState} from 'react';

import {Alert, Button, Label, Loader, SegmentedRadioGroup, Select, Text, TextInput} from '@gravity-ui/uikit';

import mapUrl from '../../knowledge/graph.json?url&no-inline';

import {NodeDetails} from './NodeDetails';
import {NodeTable} from './NodeTable';
import {filterMap, loadMap} from './model';
import type {Filters, MapData} from './model';

const GraphView = lazy(async () => {
    const {GraphView: View} = await import('./GraphView');
    return {default: View};
});

const defaultFilters: Filters = {search: '', domain: null, level: null};
type View = 'graph' | 'table';
type LoadState = {status: 'loading'} | {status: 'ready'; map: MapData} | {status: 'error'; message: string};

function Atlas({map}: {map: MapData}) {
    const [view, setView] = useState<View>('graph');
    const [filters, setFilters] = useState(defaultFilters);
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const visible = useMemo(() => filterMap(map, filters), [map, filters]);
    const nodesById = useMemo(() => new Map(map.nodes.map((node) => [node.id, node])), [map]);
    const domains = useMemo(
        () => [...new Set(map.nodes.map((node) => node.domain))].sort((a, b) => a.localeCompare(b, 'ru')),
        [map],
    );
    const levels = useMemo(() => [...new Set(map.nodes.map((node) => node.level))], [map]);
    const hasFilters = Boolean(filters.search || filters.domain !== null || filters.level !== null);

    return (
        <>
            <div className="map-heading">
                <div>
                    <Text as="h2" variant="header-2">Карта знаний</Text>
                    <div className="map-counts" role="status">
                        <span>Узлы {visible.nodes.length} из {map.nodes.length}</span>
                        <span>Связи {visible.edges.length} из {map.edges.length}</span>
                    </div>
                </div>
                <SegmentedRadioGroup<View> aria-label="Представление карты" size="l"
                    value={view} onUpdate={setView} options={[
                        {value: 'graph', content: 'Граф'},
                        {value: 'table', content: 'Таблица'},
                    ]} />
            </div>
            <div className="filters surface" role="group" aria-label="Фильтры карты">
                <div className="filter">
                    <label htmlFor="map-search">Поиск</label>
                    <TextInput id="map-search" size="l" type="search" hasClear
                        placeholder="Название или ID" value={filters.search}
                        onUpdate={(search) => setFilters((current) => ({...current, search}))} />
                </div>
                <div className="filter">
                    <label htmlFor="map-domain">Область</label>
                    <Select id="map-domain" aria-label="Область" size="l" width="max" hasClear
                        placeholder="Все области"
                        options={domains.map((domain) => ({value: domain, content: domain}))}
                        value={filters.domain === null ? [] : [filters.domain]}
                        onUpdate={([domain]) => setFilters((current) => ({...current, domain: domain ?? null}))} />
                </div>
                <div className="filter">
                    <label htmlFor="map-level">Уровень</label>
                    <Select id="map-level" aria-label="Уровень" size="l" width="max" hasClear
                        placeholder="Все уровни"
                        options={levels.map((level) => ({value: level, content: level || 'Без уровня'}))}
                        value={filters.level === null ? [] : [filters.level]}
                        onUpdate={([level]) => setFilters((current) => ({...current, level: level ?? null}))} />
                </div>
                <Button size="l" view="flat" disabled={!hasFilters} onClick={() => setFilters(defaultFilters)}>
                    Сбросить
                </Button>
            </div>
            <div className="atlas-layout">
                <section className="map-view surface" aria-label={view === 'graph' ? 'Граф' : 'Таблица'}>
                    {visible.nodes.length === 0 ? (
                        <div className="empty-state">
                            <Text as="h3" variant="subheader-3">Узлы не найдены</Text>
                            <Text as="p" variant="body-2" color="secondary">Измените запрос или сбросьте фильтры.</Text>
                        </div>
                    ) : view === 'graph' ? (
                        <Suspense fallback={<div className="empty-state"><Loader aria-label="Загрузка графа" /></div>}>
                            <GraphView nodes={visible.nodes} edges={visible.edges}
                                selectedId={selectedId} onSelect={setSelectedId} />
                        </Suspense>
                    ) : (
                        <NodeTable nodes={visible.nodes} selectedId={selectedId} onSelect={setSelectedId} />
                    )}
                </section>
                <NodeDetails node={selectedId === null ? undefined : nodesById.get(selectedId)}
                    nodesById={nodesById} edges={map.edges} visibleIds={visible.visibleIds}
                    onSelect={setSelectedId} />
            </div>
        </>
    );
}

export function App() {
    const [state, setState] = useState<LoadState>({status: 'loading'});
    const [attempt, setAttempt] = useState(0);

    useEffect(() => {
        const controller = new AbortController();
        loadMap(mapUrl, controller.signal).then(
            (map) => setState({status: 'ready', map}),
            (error: unknown) => {
                if (!controller.signal.aborted) {
                    const message = error instanceof TypeError
                        ? 'Проверьте подключение и повторите загрузку.'
                        : error instanceof Error ? error.message : 'Повторите загрузку.';
                    setState({status: 'error', message});
                }
            },
        );
        return () => controller.abort();
    }, [attempt]);

    return (
        <>
            <header className="app-header">
                <div className="page-width app-header-content">
                    <div>
                        <Text as="h1" variant="header-2" className="brand">Yggdrasil</Text>
                        <Text variant="body-1" color="secondary">Академический атлас</Text>
                    </div>
                    {state.status === 'ready' && state.map.metadata.isMock && (
                        <Label theme="warning" size="m">Demo / Mock data</Label>
                    )}
                </div>
            </header>
            <main className="page-width main">
                {state.status === 'loading' && (
                    <div className="empty-state surface" role="status">
                        <Loader />
                        <Text as="p" color="secondary">Загрузка карты…</Text>
                    </div>
                )}
                {state.status === 'error' && (
                    <Alert theme="danger" title="Не удалось загрузить карту" message={state.message}
                        actions={[{text: 'Повторить', handler: () => {
                            setState({status: 'loading'});
                            setAttempt((current) => current + 1);
                        }}]} />
                )}
                {state.status === 'ready' && <Atlas map={state.map} />}
            </main>
        </>
    );
}
