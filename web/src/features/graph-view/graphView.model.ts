export interface GraphNode {
    id: string;
    name: string;
    group: string;
    band: string;
    kind: 'root' | 'branch' | 'node';
}

export type GraphEdgeKind = 'hierarchy' | 'dependency' | 'crossGroupDependency';

export interface GraphEdge {
    id: string;
    source: string;
    target: string;
    kind: GraphEdgeKind;
}

export interface GraphFocus {
    nodeIds: ReadonlySet<string>;
    edgeIds: ReadonlySet<string>;
}

export interface GraphPresentation {
    ariaLabel: string;
    bandOrder: readonly string[];
    emptyBandLabel: string;
    edgeLabels: Record<GraphEdgeKind, string>;
    nodeLabels: {branch: string; node: string};
    hint: string;
}
