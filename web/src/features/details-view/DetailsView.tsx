import {Button, Label, Text} from "@gravity-ui/uikit";

import styles from "./DetailsView.module.scss";

export interface DetailsViewData {
    id: string;
    name: string;
    description: string;
    outsideSelection: boolean;
    facts: {label: string; value: string}[];
    related: {edgeId: string; id: string; name: string; relation: string}[];
}

interface DetailsViewProps {
    data: DetailsViewData | undefined;
    onSelect: (id: string | null) => void;
}

export function DetailsView({data, onSelect}: DetailsViewProps) {
    return (
        <aside className={styles.root} aria-labelledby="details-title">
            <div className={styles.header}>
                <Text as="h2" id="details-title" variant="subheader-2">
                    Карточка узла
                </Text>
                {data && (
                    <Button
                        view="flat"
                        size="s"
                        aria-label="Закрыть карточку узла"
                        onClick={() => onSelect(null)}
                    >
                        Закрыть
                    </Button>
                )}
            </div>
            {data ? (
                <div className={styles.content}>
                    <Text as="p" className={styles.id} color="secondary">
                        {data.id}
                    </Text>
                    <Text as="h3" variant="header-1">
                        {data.name}
                    </Text>
                    {data.outsideSelection && <Label theme="warning">Вне текущей выборки</Label>}
                    <dl className={styles.facts}>
                        {data.facts.map(({label, value}) => (
                            <Fact key={label} label={label} value={value} />
                        ))}
                    </dl>
                    <Text as="p" variant="body-2" className={styles.description}>
                        {data.description || "Описание отсутствует."}
                    </Text>
                    <section className={styles.related} aria-labelledby="related-title">
                        <Text as="h4" id="related-title" variant="subheader-1">
                            Связанные узлы
                        </Text>
                        {data.related.length ? (
                            <ul>
                                {data.related.map(({edgeId, id, name, relation}) => (
                                    <li key={edgeId}>
                                        <Text color="secondary" variant="caption-2">
                                            {relation} · {id}
                                        </Text>
                                        <button
                                            type="button"
                                            className={styles.relatedLink}
                                            onClick={() => onSelect(id)}
                                        >
                                            {name}
                                        </button>
                                    </li>
                                ))}
                            </ul>
                        ) : (
                            <Text as="p" color="secondary">
                                У этого узла нет связей.
                            </Text>
                        )}
                    </section>
                </div>
            ) : (
                <Text as="p" variant="body-2" color="secondary" className={styles.empty}>
                    Выберите узел на графе или строку в таблице.
                </Text>
            )}
        </aside>
    );
}

function Fact({label, value}: {label: string; value: string}) {
    return (
        <>
            <dt>{label}</dt>
            <dd>{value}</dd>
        </>
    );
}
