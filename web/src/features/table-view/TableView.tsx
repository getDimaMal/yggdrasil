import {Table, useTable} from '@gravity-ui/table';
import type {ColumnDef} from '@gravity-ui/table/tanstack';

import styles from './TableView.module.scss';

interface TableViewProps<T> {
    rows: T[];
    columns: ColumnDef<T>[];
    defaultColumn?: Partial<ColumnDef<T>>;
    getRowId: (row: T) => string;
    ariaLabel: string;
    selectedId: string | null;
    onSelect: (id: string) => void;
}

export function TableView<T>({
    rows,
    columns,
    defaultColumn,
    getRowId,
    ariaLabel,
    selectedId,
    onSelect,
}: TableViewProps<T>) {
    const table = useTable({
        columns,
        defaultColumn,
        data: rows,
        getRowId,
        enableSorting: true,
    });

    return (
        <div className={styles.root}>
            <Table
                table={table}
                attributes={{'aria-label': ariaLabel}}
                rowClassName={(row) => (row?.id === selectedId ? styles.selected : '')}
                onRowClick={(row) => onSelect(row.id)}
            />
        </div>
    );
}
