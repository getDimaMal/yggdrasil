import type {MapData, MapEdge, MapNode} from '../src/features/knowledge-graph/model';

function node(id: string, name: string, domain: string, type: string, level: string): MapNode {
    return {id, name, domain, type, level, description: '', externalCodes: []};
}

function edge(type: MapEdge['type'], source: string, target: string): MapEdge {
    return {id: `${type}:${source}:${target}`, type, source, target};
}

export const map: MapData = {
    metadata: {schemaVersion: 1, source: 'graph-fixture', isMock: true},
    nodes: [
        node('math', 'Mathematics', 'Mathematics', 'domain', ''),
        node('linear', 'Linear algebra', 'Mathematics', 'discipline', 'Bachelor'),
        node('vectors', 'Vector spaces', 'Mathematics', 'topic', 'Bachelor'),
        node('eigen', 'Eigenvalues', 'Mathematics', 'topic', 'Bachelor'),
        node('spectral', 'Spectral decomposition', 'Mathematics', 'topic', 'Master'),
        node('matrices', 'Matrix notation', 'Mathematics', 'topic', 'Foundation'),
        node('analysis', 'Analysis', 'Mathematics', 'discipline', 'Bachelor'),
        node('limits', 'Limits', 'Mathematics', 'topic', 'Bachelor'),
        node('units', 'Physical units', 'Mathematics', 'topic', 'Foundation'),
        node('physics', 'Physics', 'Physics', 'domain', ''),
        node('motion', 'Motion', 'Physics', 'topic', 'Foundation'),
        node('quantum', 'Quantum mechanics', 'Physics', 'discipline', 'Bachelor'),
        node('states', 'Quantum states', 'Physics', 'topic', 'Bachelor'),
    ],
    edges: [
        edge('contains', 'math', 'linear'),
        edge('contains', 'linear', 'vectors'),
        edge('contains', 'linear', 'eigen'),
        edge('contains', 'eigen', 'spectral'),
        edge('contains', 'linear', 'matrices'),
        edge('contains', 'math', 'analysis'),
        edge('contains', 'analysis', 'limits'),
        edge('contains', 'physics', 'units'),
        edge('contains', 'physics', 'motion'),
        edge('contains', 'physics', 'quantum'),
        edge('contains', 'quantum', 'states'),
        edge('prerequisite', 'matrices', 'eigen'),
        edge('prerequisite', 'motion', 'eigen'),
        edge('prerequisite', 'eigen', 'states'),
    ],
};
