import type {ColumnDef} from "@gravity-ui/table/tanstack";
import {Button} from "@gravity-ui/uikit";

import type {DetailsViewData} from "@/features/details-view";
import type {GraphEdge, GraphNode, GraphPresentation} from "@/features/graph-view";
import type {getNodeDetails, MapEdge, MapNode, NodeRelation} from "@/features/knowledge-graph";

export const graphPresentation: GraphPresentation = {
    ariaLabel: "Граф академической карты",
    bandOrder: ["", "Foundation", "Bachelor", "Master"],
    emptyBandLabel: "Без уровня",
    edgeLabels: {
        hierarchy: "Иерархия",
        dependency: "Предварительное знание",
        crossGroupDependency: "Междисциплинарная связь",
    },
    nodeLabels: {branch: "Дисциплина", node: "Тема"},
    hint: "Перетащите фон, чтобы переместить карту. Нажмите на узел, чтобы выделить его ветвь. Нажмите на фон, чтобы снять выделение.",
};

export function toGraphData(nodes: MapNode[], edges: MapEdge[], nodesById: Map<string, MapNode>) {
    const graphNodes: GraphNode[] = nodes.map((node) => ({
        id: node.id,
        name: node.name,
        group: node.domain,
        band: node.level,
        kind: node.type === "domain" ? "root" : node.type === "discipline" ? "branch" : "node",
    }));
    const graphEdges: GraphEdge[] = edges.map((edge) => ({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        kind:
            edge.type === "contains"
                ? "hierarchy"
                : nodesById.get(edge.source)?.domain !== nodesById.get(edge.target)?.domain
                  ? "crossGroupDependency"
                  : "dependency",
    }));

    return {nodes: graphNodes, edges: graphEdges};
}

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
