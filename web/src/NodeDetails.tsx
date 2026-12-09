import {Button, Label, Text} from '@gravity-ui/uikit';

import type {MapEdge, MapNode} from './model';

interface NodeDetailsProps {
    node: MapNode | undefined;
    nodesById: Map<string, MapNode>;
    edges: MapEdge[];
    visibleIds: Set<string>;
    onSelect: (id: string | null) => void;
}

export function NodeDetails({node, nodesById, edges, visibleIds, onSelect}: NodeDetailsProps) {
    const related = node ? edges.flatMap((edge) => {
        if (edge.source !== node.id && edge.target !== node.id) {
            return [];
        }
        const outgoing = edge.source === node.id;
        const other = nodesById.get(outgoing ? edge.target : edge.source);
        const relation = edge.type === 'contains'
            ? outgoing ? 'Содержит' : 'Родитель'
            : outgoing ? 'Нужно для' : 'Предварительное знание';
        return other ? [{edgeId: edge.id, node: other, relation}] : [];
    }) : [];

    return (
        <aside className="details surface" aria-labelledby="details-title">
            <div className="details-header">
                <Text as="h2" id="details-title" variant="subheader-2">Карточка узла</Text>
                {node && (
                    <Button view="flat" size="s" aria-label="Закрыть карточку узла"
                        onClick={() => onSelect(null)}>
                        Закрыть
                    </Button>
                )}
            </div>
            {node ? (
                <div className="details-content">
                    <Text as="p" className="node-id" color="secondary">{node.id}</Text>
                    <Text as="h3" variant="header-1">{node.name}</Text>
                    {!visibleIds.has(node.id) && <Label theme="warning">Вне текущей выборки</Label>}
                    <dl className="node-facts">
                        <dt>Область</dt><dd>{node.domain}</dd>
                        <dt>Уровень</dt><dd>{node.level || '—'}</dd>
                        <dt>Тип</dt><dd>{node.type}</dd>
                        <dt>Внешние коды</dt><dd>{node.externalCodes.join(', ') || '—'}</dd>
                    </dl>
                    <Text as="p" variant="body-2" className="node-description">
                        {node.description || 'Описание отсутствует.'}
                    </Text>
                    <section className="related" aria-labelledby="related-title">
                        <Text as="h4" id="related-title" variant="subheader-1">Связанные узлы</Text>
                        {related.length ? (
                            <ul>
                                {related.map(({edgeId, node: neighbor, relation}) => (
                                    <li key={edgeId}>
                                        <Text color="secondary" variant="caption-2">
                                            {relation} · {neighbor.id}
                                        </Text>
                                        <button type="button" className="related-link"
                                            onClick={() => onSelect(neighbor.id)}>
                                            {neighbor.name}
                                        </button>
                                    </li>
                                ))}
                            </ul>
                        ) : <Text as="p" color="secondary">У этого узла нет связей.</Text>}
                    </section>
                </div>
            ) : (
                <Text as="p" variant="body-2" color="secondary" className="details-empty">
                    Выберите узел на графе или строку в таблице.
                </Text>
            )}
        </aside>
    );
}
