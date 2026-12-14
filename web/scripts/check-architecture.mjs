import {readdirSync, readFileSync} from 'node:fs';
import {dirname, relative, resolve, sep} from 'node:path';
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

function* scriptImports(source, path) {
    const file = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true);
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

const errors = [];
let checked = 0;
for (const path of sourceFiles(src)) {
    const source = readFileSync(path, 'utf8');
    const imports = path.endsWith('.scss') ? styleImports(source) : scriptImports(source, path);
    const from = owner(path);
    for (const specifier of imports) {
        if (!specifier.startsWith('.')) {
            continue;
        }

        const target = resolve(dirname(path), specifier.split('?')[0]);
        if (target === graphAsset && from?.startsWith('pages/')) {
            continue;
        }
        checked += 1;
        if (!permitted(from, owner(target))) {
            errors.push(`${relative(src, path)} -> ${specifier}`);
        }
    }
}

if (errors.length) {
    console.error('Invalid Atlas module dependencies:\n' + errors.join('\n'));
    process.exitCode = 1;
} else {
    console.log(`Atlas architecture: ${checked} relative dependencies verified.`);
}
