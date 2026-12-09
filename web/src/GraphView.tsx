import {useEffect, useMemo} from 'react';

import {
    BlockConnection, CanvasBlock, ECameraScaleLevel, ECanDrag, ESelectionStrategy,
    GraphState, MultipointConnection,
} from '@gravity-ui/graph';
import type {TBlock, TGraphConfig} from '@gravity-ui/graph';
import {GraphCanvas, GraphPortal, useGraph, useGraphEvent} from '@gravity-ui/graph/react';
import {Button, Text} from '@gravity-ui/uikit';

import {blockConnectionPoint, EDGE_COLORS, getGraphFocus, toGraphEntities} from './graphAdapter';
import type {MapEdge, MapNode} from './model';

const BLOCK_STYLES = {
    normal: {
        domain: '#235849', fill: '#ffffff', border: '#8fa699', text: '#172b23', width: 1.6,
        discipline: {fill: '#d9e9f5', border: '#65849d', accent: '#557a97'},
    },
    selected: {
        domain: '#144535', fill: '#d6f1e2', border: '#146f52', text: '#123829', width: 3,
        discipline: {fill: '#c5dfee', border: '#146f52', accent: '#355f82'},
    },
    related: {
        domain: '#39715b', fill: '#e6f3eb', border: '#62937c', text: '#244739', width: 2,
        discipline: {fill: '#d7eafa', border: '#668aa4', accent: '#557a97'},
    },
    muted: {
        domain: '#e4ece6', fill: '#f8faf8', border: '#d6e2d9', text: '#65756b', width: 1.4,
        discipline: {fill: '#eaf0f5', border: '#c7d4df', accent: '#a8bccc'},
    },
};

type BlockAppearance = keyof typeof BLOCK_STYLES;

class AtlasBlock extends CanvasBlock<TBlock<{appearance?: BlockAppearance}>> {
    override getConnectionPoint(direction: 'in' | 'out') {
        return blockConnectionPoint(this.connectedState, direction);
    }

    override render() {
        const {ctx, camera} = this.context;
        const {x, y, width, height, name, meta, is} = this.state;
        const appearance = meta?.appearance ?? 'normal';
        const style = BLOCK_STYLES[appearance];
        const root = is === 'domain';
        const discipline = is === 'discipline';

        ctx.save();
        ctx.beginPath();
        ctx.roundRect(x, y, width, height, 6);
        ctx.fillStyle = root ? style.domain : discipline ? style.discipline.fill : style.fill;
        ctx.fill();
        ctx.strokeStyle = root && appearance === 'normal' ? style.domain
            : discipline ? style.discipline.border : style.border;
        ctx.lineWidth = style.width + (discipline ? 0.6 : 0);
        ctx.stroke();

        if (discipline) {
            ctx.fillStyle = style.discipline.accent;
            ctx.fillRect(x + width - 11, y + 7, 5, height - 14);
        }

        if (camera.getCameraScale() >= 0.22) {
            ctx.fillStyle = root && appearance !== 'muted' ? '#ffffff' : style.text;
            ctx.font = discipline ? '700 16px system-ui' : root ? '600 15px system-ui' : '500 15px system-ui';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillText(name, x + 10, y + height / 2, width - (discipline ? 26 : 20));
        }
        ctx.restore();
    }
}

class AtlasConnection extends MultipointConnection {
    override createArrowPath() {
        // Prerequisites use the default Bezier path and its arrow.
        return this.getPoints().length === 0
            ? BlockConnection.prototype.createArrowPath.call(this)
            : super.createArrowPath();
    }

    override styleArrow(ctx: CanvasRenderingContext2D): {type: 'stroke'} {
        this.setRenderStyles(ctx, this.state, false);
        ctx.setLineDash([]);
        return {type: 'stroke'};
    }
}

const settings: TGraphConfig['settings'] = {
    canDrag: ECanDrag.NONE,
    canDragCamera: true,
    canZoomCamera: true,
    canCreateNewConnections: false,
    useBlocksAnchors: false,
    showConnectionArrows: true,
    useBezierConnections: true,
    bezierConnectionDirection: 'vertical',
    // AtlasBlock draws on canvas at every zoom level, including close-ups.
    getCameraBlockScaleLevel: () => ECameraScaleLevel.Schematic,
    blockComponents: {node: AtlasBlock, discipline: AtlasBlock, domain: AtlasBlock},
    connection: AtlasConnection,
};

const viewConfiguration = {
    colors: {
        canvas: {
            belowLayerBackground: '#f7faf8',
            layerBackground: '#f7faf8',
            dots: '#dce6df',
            border: '#f7faf8',
        },
    },
};

const legend = [
    {label: 'Иерархия', color: EDGE_COLORS.contains},
    {label: 'Предварительное знание', color: EDGE_COLORS.prerequisite, dashed: true},
    {label: 'Междисциплинарная связь', color: EDGE_COLORS.crossDomain, dashed: true},
];

const nodeLegend: {label: string; fill: string; border: string; accent?: string}[] = [
    {label: 'Дисциплина', ...BLOCK_STYLES.normal.discipline},
    {label: 'Тема', fill: BLOCK_STYLES.normal.fill, border: BLOCK_STYLES.normal.border},
];

interface GraphViewProps {
    nodes: MapNode[];
    edges: MapEdge[];
    selectedId: string | null;
    onSelect: (id: string | null) => void;
}

export function GraphView({nodes, edges, selectedId, onSelect}: GraphViewProps) {
    const {graph, start, setEntities} = useGraph({settings, viewConfiguration});
    const entities = useMemo(() => toGraphEntities(nodes, edges), [nodes, edges]);

    useGraphEvent(graph, 'click', ({target}, event) => {
        event.preventDefault();
        if (target instanceof AtlasBlock) {
            onSelect(String(target.getEntityId()));
        } else if (!(target instanceof AtlasConnection)) {
            onSelect(null);
        }
    });

    useEffect(() => {
        setEntities({blocks: entities.blocks, connections: entities.connections});
        graph.zoomTo(entities.bounds, {padding: 24});
    }, [entities, graph, setEntities]);

    useEffect(() => {
        const activeId = entities.blocks.some((block) => block.id === selectedId) ? selectedId : null;
        const focus = activeId === null ? null : getGraphFocus(activeId, edges);

        graph.updateEntities({
            blocks: entities.blocks.map((block) => {
                let appearance: BlockAppearance = 'normal';
                if (focus) {
                    appearance = block.id === activeId ? 'selected'
                        : focus.nodeIds.has(String(block.id)) ? 'related' : 'muted';
                }
                return {...block, meta: {appearance}};
            }),
            connections: entities.connections.map(({id, styles}) => ({
                id,
                styles: {
                    ...styles,
                    background: focus && !focus.edgeIds.has(id) ? '#dce3df' : styles.background,
                },
            })),
        });
        graph.selectionService.select({
            block: activeId === null ? [] : [activeId],
            connection: focus ? [...focus.edgeIds] : [],
        }, ESelectionStrategy.REPLACE);
    }, [edges, entities, graph, selectedId]);

    function zoomBy(factor: number) {
        graph.zoom({scale: graph.cameraService.getCameraScale() * factor});
    }

    return (
        <>
            <div className="graph-toolbar">
                <div className="graph-legends">
                    <ul className="legend" aria-label="Типы связей">
                        {legend.map(({label, color, dashed}) => (
                            <li key={label}>
                                <span aria-hidden="true" className={dashed ? 'legend-dash' : ''}
                                    style={{borderColor: color}} />
                                {label}
                            </li>
                        ))}
                    </ul>
                    <ul className="legend node-legend" aria-label="Типы узлов">
                        {nodeLegend.map(({label, fill, border, accent}) => (
                            <li key={label}>
                                <span aria-hidden="true" style={{
                                    backgroundColor: fill,
                                    borderColor: border,
                                    boxShadow: accent ? `inset -3px 0 ${accent}` : undefined,
                                }} />
                                {label}
                            </li>
                        ))}
                    </ul>
                </div>
                <div className="zoom-controls">
                    <Button size="s" onClick={() => zoomBy(1 / 1.3)} aria-label="Уменьшить">−</Button>
                    <Button size="s" onClick={() => zoomBy(1.3)} aria-label="Увеличить">+</Button>
                    <Button size="s" onClick={() => graph.zoomTo(entities.bounds, {padding: 24})}>
                        Вся выборка
                    </Button>
                </div>
            </div>
            <div className="graph-stage" role="region" aria-label="Граф академической карты">
                <GraphCanvas graph={graph} onStateChanged={({state}) => {
                    if (state === GraphState.ATTACHED) {
                        start();
                    }
                }}>
                    <GraphPortal zIndex={1} transformByCameraPosition>
                        {entities.levelBands.map(({level, rect}) => (
                            <div key={level} className="graph-level-band" data-level={level}
                                style={{left: rect.x, top: rect.y, width: rect.width, height: rect.height}}>
                                <span className="graph-level-label">{level || 'Без уровня'}</span>
                            </div>
                        ))}
                    </GraphPortal>
                </GraphCanvas>
            </div>
            <div className="graph-hint">
                <Text color="secondary" variant="caption-2">
                    Перетащите фон, чтобы переместить карту. Нажмите на узел, чтобы выделить его ветвь.
                    Нажмите на фон, чтобы снять выделение.
                </Text>
            </div>
        </>
    );
}
