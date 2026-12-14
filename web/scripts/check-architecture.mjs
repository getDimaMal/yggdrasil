import {readdirSync, readFileSync} from 'node:fs';
import {basename, dirname, relative, resolve, sep} from 'node:path';
import {fileURLToPath} from 'node:url';
import ts from 'typescript';

const src = fileURLToPath(new URL('../src/', import.meta.url));
const graphAsset = resolve(src, '../../knowledge/graph.json');

function* sourceFiles(directory) {
    for (const entry of readdirSync(directory, {withFileTypes: true})) {
        const path = resolve(directory, entry.name);
        if (entry.isDirectory()) {
            yield* sourceFiles(path);
        } else if (/\.(?:[jt]sx?|scss)$/.test(entry.name)) {
            yield path;
        }
    }
}

function owner(path) {
    const parts = relative(src, path).split(sep);
    if (parts[0] === '..') {
        return null;
    }
    if (parts[0] === 'core') {
        return 'core';
    }
    if (parts[0] === 'features' || parts[0] === 'pages') {
        return parts.slice(0, 2).join('/');
    }
    return 'app';
}

function permitted(from, to) {
    if (from === to || to === 'core') {
        return true;
    }
    if (from === 'app') {
        return to?.startsWith('pages/');
    }
    return from?.startsWith('pages/') && to?.startsWith('features/');
}

function* scriptImports(file) {
    function* visit(node) {
        let specifier;
        if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
            specifier = node.moduleSpecifier;
        } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
            specifier = node.arguments[0];
        } else if (ts.isImportTypeNode(node) && ts.isLiteralTypeNode(node.argument)) {
            specifier = node.argument.literal;
        }

        if (specifier && ts.isStringLiteralLike(specifier)) {
            yield specifier.text;
        }

        for (const child of node.getChildren(file)) {
            yield* visit(child);
        }
    }
    yield* visit(file);
}

function* styleImports(source) {
    for (const match of source.matchAll(/@(?:use|forward|import)\s+['"]([^'"]+)['"]/g)) {
        yield match[1];
    }
}

const paths = [...sourceFiles(src)].sort();
const known = new Set(paths);
const dependencies = new Map(paths.map((path) => [path, new Set()]));

function resolveSource(target) {
    return [
        target,
        ...['.ts', '.tsx', '.js', '.jsx', '.scss'].map((extension) => target + extension),
        resolve(dirname(target), '_' + basename(target) + '.scss'),
        ...['index.ts', 'index.tsx', 'index.js', 'index.jsx'].map((name) => resolve(target, name)),
    ].find((candidate) => known.has(candidate));
}

function isModule(ownerName) {
    return ownerName?.startsWith('features/') || ownerName?.startsWith('pages/');
}

function publicIndex(ownerName) {
    return resolve(src, ownerName, 'index.ts');
}

function checkPublicApi(file) {
    return file.statements.every(
        (statement) =>
            ts.isExportDeclaration(statement) &&
            statement.moduleSpecifier &&
            ts.isStringLiteralLike(statement.moduleSpecifier) &&
            statement.moduleSpecifier.text.startsWith('./') &&
            statement.exportClause &&
            ts.isNamedExports(statement.exportClause) &&
            statement.exportClause.elements.length > 0 &&
            statement.exportClause.elements.every(
                (element) => element.name.text !== 'default' && element.propertyName?.text !== 'default',
            ),
    );
}

function isTestOnly(path) {
    return relative(src, path).split(sep).includes('tests') || /\.(?:test|spec|fixture|mock)\.[jt]sx?$/.test(path);
}

function importViolation(from, to, resolved, specifier) {
    if (!resolved || !permitted(from, to)) {
        return 'unresolved or forbidden dependency';
    }
    if (from === to) {
        if (isModule(from) && resolved === publicIndex(from)) {
            return 'internal imports must not use their own public API';
        }
        return specifier.startsWith('.') ? null : 'use a relative import within the owner';
    }
    if (!specifier.startsWith('@/')) {
        return 'use the @/ alias between owners';
    }
    if (isModule(to) && (resolved !== publicIndex(to) || specifier !== '@/' + to)) {
        return 'import the public module API, not an internal file';
    }
    return null;
}

const errors = [];
let checked = 0;
const moduleOwners = new Set(paths.map(owner).filter(isModule));
for (const moduleOwner of moduleOwners) {
    if (!known.has(publicIndex(moduleOwner))) {
        errors.push(moduleOwner + ': missing index.ts public API');
    }
}
for (const path of paths) {
    const source = readFileSync(path, 'utf8');
    const from = owner(path);
    const file = path.endsWith('.scss') ? null : ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true);
    if (file && isModule(from) && path === publicIndex(from) && !checkPublicApi(file)) {
        errors.push(relative(src, path) + ': public API must contain only explicit named local re-exports');
    }

    const imports = file ? scriptImports(file) : styleImports(source);
    for (const specifier of imports) {
        if (
            !isTestOnly(path) &&
            /^(?:vitest|@vitest\/[^/]+|@testing-library\/[^/]+|@playwright\/test|playwright|jsdom)(?:\/|$)/.test(
                specifier,
            )
        ) {
            errors.push(`${relative(src, path)} -> ${specifier}: production code must not import test libraries`);
            continue;
        }
        const aliased = specifier.startsWith('@/');
        const local = specifier.startsWith('.');
        if (specifier.startsWith('/')) {
            errors.push(`${relative(src, path)} -> ${specifier}: use a relative import or the @/ alias`);
            continue;
        }
        if (!aliased && !local) {
            continue;
        }

        const request = specifier.split('?')[0];
        const target = aliased ? resolve(src, request.slice(2)) : resolve(dirname(path), request);
        if (local && target === graphAsset && from?.startsWith('pages/')) {
            continue;
        }

        checked += 1;
        const resolved = resolveSource(target);
        const violation =
            resolved && !isTestOnly(path) && isTestOnly(resolved)
                ? 'production code must not import test-only files'
                : importViolation(from, resolved ? owner(resolved) : null, resolved, specifier);
        if (violation) {
            errors.push(`${relative(src, path)} -> ${specifier}: ${violation}`);
            continue;
        }
        dependencies.get(path).add(resolved);
    }
}

const visited = new Set();
const active = new Set();
function checkCycles(path, trail) {
    if (active.has(path)) {
        const cycle = [...trail.slice(trail.indexOf(path)), path].map((file) => relative(src, file));
        errors.push('Circular dependency: ' + cycle.join(' -> '));
        return;
    }
    if (visited.has(path)) {
        return;
    }

    active.add(path);
    for (const dependency of dependencies.get(path)) {
        checkCycles(dependency, [...trail, path]);
    }
    active.delete(path);
    visited.add(path);
}

for (const path of paths) {
    checkCycles(path, []);
}

if (errors.length) {
    console.error('Invalid Atlas module dependencies:\n' + errors.join('\n'));
    process.exitCode = 1;
} else {
    console.log(`Atlas architecture: ${checked} internal dependencies verified; public APIs valid; no cycles.`);
}
