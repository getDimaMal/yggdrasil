import {useEffect, useMemo} from 'react';

import {CanvasBlock, ECameraScaleLevel, ECanDrag, GraphState} from '@gravity-ui/graph';
import type {TGraphConfig} from '@gravity-ui/graph';
import {GraphCanvas, useGraph, useGraphEvent} from '@gravity-ui/graph/react';
import {Button, Text} from '@gravity-ui/uikit';

import {EDGE_COLORS, toGraphEntities} from './graphAdapter';
import type {MapEdge, MapNode} from './model';

class AtlasBlock extends CanvasBlock {
    getConnectionPoint(direction: 'in' | 'out') {
        const {x, y, height} = this.connectedState;
        return {x, y: y + height * (direction === 'out' ? 0.75 : 0.5)};
    }

    render() {
        const {ctx, camera} = this.context;
        const {x, y, width, height, name, selected, is} = this.state;
        const root = is === 'domain';

        ctx.save();
        ctx.beginPath();
        ctx.roundRect(x, y, width, height, 6);
        ctx.fillStyle = root ? '#235849' : selected ? '#e4f5ec' : '#ffffff';
        ctx.fill();
        ctx.strokeStyle = selected ? '#19785b' : root ? '#235849' : '#acbcb3';
        ctx.lineWidth = selected ? 3 : 1.4;
        ctx.stroke();

        if (camera.getCameraScale() >= 0.22) {
            ctx.fillStyle = root ? '#ffffff' : '#172b23';
            ctx.font = root ? '600 16px system-ui' : '15px system-ui';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillText(name, x + 10, y + height / 2, width - 20);
        }
        ctx.restore();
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
    blockComponents: {node: AtlasBlock, domain: AtlasBlock},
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
        if (target instanceof CanvasBlock) {
            event.preventDefault();
            onSelect(String(target.getEntityId()));
        }
    });

    useEffect(() => {
        setEntities(entities);
        graph.zoomTo('center', {padding: 24});
    }, [entities, graph, setEntities]);

    useEffect(() => {
        if (selectedId && entities.blocks.some((block) => block.id === selectedId)) {
            graph.api.selectBlocks([selectedId], true);
        } else {
            graph.api.unsetSelection();
        }
    }, [entities, graph, selectedId]);

    function zoomBy(factor: number) {
        graph.zoom({scale: graph.cameraService.getCameraScale() * factor});
    }

    return (
        <>
            <div className="graph-toolbar">
                <ul className="legend" aria-label="Типы связей">
                    {legend.map(({label, color, dashed}) => (
                        <li key={label}>
                            <span aria-hidden="true" className={dashed ? 'legend-dash' : ''}
                                style={{borderColor: color}} />
                            {label}
                        </li>
                    ))}
                </ul>
                <div className="zoom-controls">
                    <Button size="s" onClick={() => zoomBy(1 / 1.3)} aria-label="Уменьшить">−</Button>
                    <Button size="s" onClick={() => zoomBy(1.3)} aria-label="Увеличить">+</Button>
                    <Button size="s" onClick={() => graph.zoomTo('center', {padding: 24})}>
                        Вся выборка
                    </Button>
                </div>
            </div>
            <div className="graph-stage" role="region" aria-label="Граф академической карты">
                <GraphCanvas graph={graph} onStateChanged={({state}) => {
                    if (state === GraphState.ATTACHED) {
                        start();
                    }
                }} />
            </div>
            <div className="graph-hint">
                <Text color="secondary" variant="caption-2">
                    Перетащите фон, чтобы переместить карту. Нажмите на узел, чтобы открыть его карточку.
                </Text>
            </div>
        </>
    );
}
