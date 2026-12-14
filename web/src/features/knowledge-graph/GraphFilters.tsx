import {Button, Select, TextInput} from "@gravity-ui/uikit";

import {defaultFilters} from "./filterGraph";

import type {Dispatch, SetStateAction} from "react";
import type {Filters} from "./knowledgeGraph.model";

import styles from "./GraphFilters.module.scss";

interface GraphFiltersProps {
    filters: Filters;
    domains: string[];
    levels: string[];
    onChange: Dispatch<SetStateAction<Filters>>;
}

export function GraphFilters({filters, domains, levels, onChange}: GraphFiltersProps) {
    const hasFilters = Boolean(filters.search || filters.domain !== null || filters.level !== null);

    return (
        <div className={styles.root} role="group" aria-label="Фильтры карты">
            <div className={styles.field}>
                <label htmlFor="map-search">Поиск</label>
                <TextInput
                    id="map-search"
                    size="l"
                    type="search"
                    hasClear
                    placeholder="Название или ID"
                    value={filters.search}
                    onUpdate={(search) => onChange((current) => ({...current, search}))}
                />
            </div>
            <div className={styles.field}>
                <label htmlFor="map-domain">Область</label>
                <Select
                    id="map-domain"
                    aria-label="Область"
                    size="l"
                    width="max"
                    hasClear
                    placeholder="Все области"
                    options={domains.map((domain) => ({value: domain, content: domain}))}
                    value={filters.domain === null ? [] : [filters.domain]}
                    onUpdate={([domain]) =>
                        onChange((current) => ({...current, domain: domain ?? null}))
                    }
                />
            </div>
            <div className={styles.field}>
                <label htmlFor="map-level">Уровень</label>
                <Select
                    id="map-level"
                    aria-label="Уровень"
                    size="l"
                    width="max"
                    hasClear
                    placeholder="Все уровни"
                    options={levels.map((level) => ({
                        value: level,
                        content: level || "Без уровня",
                    }))}
                    value={filters.level === null ? [] : [filters.level]}
                    onUpdate={([level]) =>
                        onChange((current) => ({...current, level: level ?? null}))
                    }
                />
            </div>
            <Button
                size="l"
                view="flat"
                disabled={!hasFilters}
                onClick={() => onChange(defaultFilters)}
            >
                Сбросить
            </Button>
        </div>
    );
}
