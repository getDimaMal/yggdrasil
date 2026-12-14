import {describe, expect, it} from 'vitest';

import {defaultFilters, filterGraph, getFilterOptions} from '../filterGraph';
import {createGraphFixture} from './knowledgeGraph.fixture';

describe('filterGraph', () => {
    it('preserves all nodes and edges with default filters', () => {
        const map = createGraphFixture();
        const result = filterGraph(map, defaultFilters);

        expect(result.nodes).toEqual(map.nodes);
        expect(result.edges).toEqual(map.edges);
        expect(result.visibleIds).toEqual(new Set(map.nodes.map(({id}) => id)));
    });

    it.each(['  вЕКТОРЫ  ', '  VeCtOrS  '])('matches a normalized name or ID: %s', (search) => {
        const result = filterGraph(createGraphFixture(), {...defaultFilters, search});

        expect(result.nodes.map(({id}) => id)).toEqual(['vectors']);
        expect(result.edges).toEqual([]);
    });

    it('combines domain and level and keeps only edges with two visible endpoints', () => {
        const result = filterGraph(createGraphFixture(), {
            search: '',
            domain: 'Mathematics',
            level: 'Bachelor',
        });

        expect(result.nodes.map(({id}) => id)).toEqual(['linear', 'vectors', 'eigen']);
        expect(result.edges.map(({id}) => id)).toEqual(['linear-vectors', 'linear-eigen']);
    });

    it('distinguishes an empty level from the unrestricted level', () => {
        const result = filterGraph(createGraphFixture(), {...defaultFilters, level: ''});

        expect(result.nodes.map(({id}) => id)).toEqual(['math', 'physics']);
        expect(result.edges).toEqual([]);
    });

    it('returns an empty selection for an unmatched query', () => {
        const result = filterGraph(createGraphFixture(), {...defaultFilters, search: 'unmatched'});

        expect(result).toEqual({nodes: [], edges: [], visibleIds: new Set()});
    });

    it('does not mutate the source map', () => {
        const map = createGraphFixture();
        const before = structuredClone(map);

        filterGraph(map, {...defaultFilters, domain: 'Physics'});
        expect(map).toEqual(before);
    });
});

describe('getFilterOptions', () => {
    it('returns unique domains and levels including the empty level', () => {
        expect(getFilterOptions(createGraphFixture())).toEqual({
            domains: ['Mathematics', 'Physics'],
            levels: ['', 'Bachelor', 'Master', 'Foundation'],
        });
    });

    it('handles an empty map', () => {
        const map = {...createGraphFixture(), nodes: [], edges: []};

        expect(getFilterOptions(map)).toEqual({domains: [], levels: []});
    });
});
