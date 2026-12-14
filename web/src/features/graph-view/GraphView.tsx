import {useEffect, useMemo} from "react";
import {
    BlockConnection,
    CanvasBlock,
    ECameraScaleLevel,
    ECanDrag,
    ESelectionStrategy,
    GraphState,
    MultipointConnection,
} from "@gravity-ui/graph";
import {GraphCanvas, GraphPortal, useGraph, useGraphEvent} from "@gravity-ui/graph/react";
import {Button, Text} from "@gravity-ui/uikit";

import {blockConnectionPoint, EDGE_COLORS, toGraphEntities} from "./graph.adapter";

import type {GraphEdge, GraphFocus, GraphNode, GraphPresentation} from "./graphView.model";
import type {TBlock, TGraphConfig} from "@gravity-ui/graph";

import styles from "./GraphView.module.scss";

const BLOCK_STYLES = {
    normal: {
        root: "#235849",
        fill: "#ffffff",
        border: "#8fa699",
        text: "#172b23",
        width: 1.6,
        branch: {fill: "#d9e9f5", border: "#65849d", accent: "#557a97"},
    },
    selected: {
        root: "#144535",
        fill: "#d6f1e2",
        border: "#146f52",
        text: "#123829",
        width: 3,
        branch: {fill: "#c5dfee", border: "#146f52", accent: "#355f82"},
    },
    related: {
        root: "#39715b",
        fill: "#e6f3eb",
        border: "#62937c",
        text: "#244739",
        width: 2,
        branch: {fill: "#d7eafa", border: "#668aa4", accent: "#557a97"},
    },
    muted: {
        root: "#e4ece6",
        fill: "#f8faf8",
        border: "#d6e2d9",
        text: "#65756b",
        width: 1.4,
        branch: {fill: "#eaf0f5", border: "#c7d4df", accent: "#a8bccc"},
    },
};

type BlockAppearance = keyof typeof BLOCK_STYLES;

class GraphBlock extends CanvasBlock<TBlock<{appearance?: BlockAppearance}>> {
    override getConnectionPoint(direction: "in" | "out") {
        return blockConnectionPoint(this.connectedState, direction);
    }

    override render() {
        const {ctx, camera} = this.context;
        const {x, y, width, height, name, meta, is} = this.state;
        const appearance = meta?.appearance ?? "normal";
        const style = BLOCK_STYLES[appearance];
        const root = is === "root";
        const branch = is === "branch";

        ctx.save();
        ctx.beginPath();
        ctx.roundRect(x, y, width, height, 6);
        ctx.fillStyle = root ? style.root : branch ? style.branch.fill : style.fill;
        ctx.fill();
        ctx.strokeStyle =
            root && appearance === "normal"
                ? style.root
                : branch
                  ? style.branch.border
                  : style.border;
        ctx.lineWidth = style.width + (branch ? 0.6 : 0);
        ctx.stroke();

        if (branch) {
            ctx.fillStyle = style.branch.accent;
            ctx.fillRect(x + width - 11, y + 7, 5, height - 14);
        }

        if (camera.getCameraScale() >= 0.22) {
            ctx.fillStyle = root && appearance !== "muted" ? "#ffffff" : style.text;
            ctx.font = branch
                ? "700 16px system-ui"
                : root
                  ? "600 15px system-ui"
                  : "500 15px system-ui";
            ctx.textAlign = "left";
            ctx.textBaseline = "middle";
            ctx.fillText(name, x + 10, y + height / 2, width - (branch ? 26 : 20));
        }
        ctx.restore();
    }
}

class GraphConnection extends MultipointConnection {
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

const settings: TGraphConfig["settings"] = {
    canDrag: ECanDrag.NONE,
    canDragCamera: true,
    canZoomCamera: true,
    canCreateNewConnections: false,
    useBlocksAnchors: false,
    showConnectionArrows: true,
    useBezierConnections: true,
    bezierConnectionDirection: "vertical",
    // GraphBlock draws on canvas at every zoom level, including close-ups.
    getCameraBlockScaleLevel: () => ECameraScaleLevel.Schematic,
    blockComponents: {node: GraphBlock, branch: GraphBlock, root: GraphBlock},
    connection: GraphConnection,
};

const viewConfiguration = {
    colors: {
        canvas: {
            belowLayerBackground: "#f7faf8",
            layerBackground: "#f7faf8",
            dots: "#dce6df",
            border: "#f7faf8",
        },
    },
};

interface GraphViewProps {
    nodes: GraphNode[];
    edges: GraphEdge[];
    selectedId: string | null;
    selectionFocus: GraphFocus | null;
    presentation: GraphPresentation;
    onSelect: (id: string | null) => void;
}

export function GraphView({
    nodes,
    edges,
    selectedId,
    selectionFocus,
    presentation,
    onSelect,
}: GraphViewProps) {
    const {graph, start, setEntities} = useGraph({settings, viewConfiguration});
    const entities = useMemo(
        () => toGraphEntities(nodes, edges, presentation.bandOrder),
        [nodes, edges, presentation.bandOrder],
    );
    const legend = [
        {label: presentation.edgeLabels.hierarchy, color: EDGE_COLORS.hierarchy},
        {label: presentation.edgeLabels.dependency, color: EDGE_COLORS.dependency, dashed: true},
        {
            label: presentation.edgeLabels.crossGroupDependency,
            color: EDGE_COLORS.crossGroupDependency,
            dashed: true,
        },
    ];
    const nodeLegend: {label: string; fill: string; border: string; accent?: string}[] = [
        {label: presentation.nodeLabels.branch, ...BLOCK_STYLES.normal.branch},
        {
            label: presentation.nodeLabels.node,
            fill: BLOCK_STYLES.normal.fill,
            border: BLOCK_STYLES.normal.border,
        },
    ];

    useGraphEvent(graph, "click", ({target}, event) => {
        event.preventDefault();
        if (target instanceof GraphBlock) {
            onSelect(String(target.getEntityId()));
        } else if (!(target instanceof GraphConnection)) {
            onSelect(null);
        }
    });

    useEffect(() => {
        setEntities({blocks: entities.blocks, connections: entities.connections});
        graph.zoomTo(entities.bounds, {padding: 24});
    }, [entities, graph, setEntities]);

    useEffect(() => {
        const activeId = entities.blocks.some((block) => block.id === selectedId)
            ? selectedId
            : null;
        const focus = activeId === null ? null : selectionFocus;

        graph.updateEntities({
            blocks: entities.blocks.map((block) => {
                let appearance: BlockAppearance = "normal";
                if (focus) {
                    appearance =
                        block.id === activeId
                            ? "selected"
                            : focus.nodeIds.has(String(block.id))
                              ? "related"
                              : "muted";
                }
                return {...block, meta: {appearance}};
            }),
            connections: entities.connections.map(({id, styles: connectionStyles}) => ({
                id,
                styles: {
                    ...connectionStyles,
                    background:
                        focus && !focus.edgeIds.has(id) ? "#dce3df" : connectionStyles.background,
                },
            })),
        });
        graph.selectionService.select(
            {
                block: activeId === null ? [] : [activeId],
                connection: focus ? [...focus.edgeIds] : [],
            },
            ESelectionStrategy.REPLACE,
        );
    }, [entities, graph, selectedId, selectionFocus]);

    function zoomBy(factor: number) {
        graph.zoom({scale: graph.cameraService.getCameraScale() * factor});
    }

    return (
        <>
            <div className={styles.toolbar}>
                <div className={styles.legends}>
                    <ul className={styles.legend} aria-label="Типы связей">
                        {legend.map(({label, color, dashed}) => (
                            <li key={label}>
                                <span
                                    aria-hidden="true"
                                    className={dashed ? styles.dashed : ""}
                                    style={{borderColor: color}}
                                />
                                {label}
                            </li>
                        ))}
                    </ul>
                    <ul
                        className={[styles.legend, styles.nodeLegend].join(" ")}
                        aria-label="Типы узлов"
                    >
                        {nodeLegend.map(({label, fill, border, accent}) => (
                            <li key={label}>
                                <span
                                    aria-hidden="true"
                                    style={{
                                        backgroundColor: fill,
                                        borderColor: border,
                                        boxShadow: accent ? `inset -3px 0 ${accent}` : undefined,
                                    }}
                                />
                                {label}
                            </li>
                        ))}
                    </ul>
                </div>
                <div className={styles.zoomControls}>
                    <Button size="s" onClick={() => zoomBy(1 / 1.3)} aria-label="Уменьшить">
                        −
                    </Button>
                    <Button size="s" onClick={() => zoomBy(1.3)} aria-label="Увеличить">
                        +
                    </Button>
                    <Button size="s" onClick={() => graph.zoomTo(entities.bounds, {padding: 24})}>
                        Вся выборка
                    </Button>
                </div>
            </div>
            <div className={styles.stage} role="region" aria-label={presentation.ariaLabel}>
                <GraphCanvas
                    graph={graph}
                    onStateChanged={({state}) => {
                        if (state === GraphState.ATTACHED) {
                            start();
                        }
                    }}
                >
                    <GraphPortal zIndex={1} transformByCameraPosition>
                        {entities.bands.map(({band, rect}) => (
                            <div
                                key={band}
                                className={styles.levelBand}
                                data-level={band}
                                data-testid="graph-level-band"
                                style={{
                                    left: rect.x,
                                    top: rect.y,
                                    width: rect.width,
                                    height: rect.height,
                                }}
                            >
                                <span className={styles.levelLabel} data-testid="graph-level-label">
                                    {band || presentation.emptyBandLabel}
                                </span>
                            </div>
                        ))}
                    </GraphPortal>
                </GraphCanvas>
            </div>
            <div className={styles.hint}>
                <Text color="secondary" variant="caption-2">
                    {presentation.hint}
                </Text>
            </div>
        </>
    );
}
