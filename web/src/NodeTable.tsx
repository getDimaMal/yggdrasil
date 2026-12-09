import {useMemo} from 'react';

import {Table, useTable} from '@gravity-ui/table';
import type {ColumnDef} from '@gravity-ui/table/tanstack';
import {Button} from '@gravity-ui/uikit';

import type {MapNode} from './model';

const collator = new Intl.Collator('ru', {numeric: true});
const defaultColumn: Partial<ColumnDef<MapNode>> = {
    sortingFn: (left, right, column) => collator.compare(
        left.getValue<string>(column), right.getValue<string>(column),
    ),
};

interface NodeTableProps {
    nodes: MapNode[];
    selectedId: string | null;
    onSelect: (id: string) => void;
}

export function NodeTable({nodes, selectedId, onSelect}: NodeTableProps) {
    const columns = useMemo<ColumnDef<MapNode>[]>(() => [
        {accessorKey: 'id', header: 'ID', size: 108},
        {
            accessorKey: 'name',
            header: 'Название',
            size: 280,
            cell: ({row}) => (
                <Button size="s" view="flat" selected={row.id === selectedId} onClick={(event) => {
                    event.stopPropagation();
                    onSelect(row.id);
                }}>
                    {row.original.name}
                </Button>
            ),
        },
        {accessorKey: 'domain', header: 'Область'},
        {accessorKey: 'level', header: 'Уровень', cell: ({row}) => row.original.level || '—'},
        {accessorKey: 'type', header: 'Тип'},
    ], [onSelect, selectedId]);
    const table = useTable({
        columns,
        defaultColumn,
        data: nodes,
        getRowId: (node) => node.id,
        enableSorting: true,
    });

    return (
        <div className="table-stage">
            <Table
                table={table}
                attributes={{'aria-label': 'Узлы академической карты'}}
                rowClassName={(row) => row?.id === selectedId ? 'node-row-selected' : ''}
                onRowClick={(row) => onSelect(row.id)}
            />
        </div>
    );
}
