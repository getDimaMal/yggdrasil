interface Item {
    id: string;
    label: string;
    active: boolean;
}

export function indexActiveItems(items: Item[]) {
    const activeItems = items.filter((item) => item.active);
    const index = new Map(activeItems.map((item) => [item.id, item]));

    return index;
}
