import {createRequire} from "node:module";

import js from "@eslint/js";
import eslintConfigPrettier from "eslint-config-prettier";
import react from "eslint-plugin-react";
import reactHooks from "eslint-plugin-react-hooks";
import simpleImportSort from "eslint-plugin-simple-import-sort";
import globals from "globals";
import tseslint from "typescript-eslint";

import controlFlowBraces from "./scripts/eslint/control-flow-braces.mjs";

const reactVersion = createRequire(import.meta.url)("react/package.json").version;

const sourceFiles = ["src/**/*.{js,jsx,ts,tsx}"];
const testFiles = ["src/**/tests/**", "src/**/*.{test,spec,fixture,mock}.{js,jsx,ts,tsx}"];
const publicApiFiles = ["src/{features,pages}/*/index.ts"];

function restrictImports(pattern, message) {
    return {
        selector:
            ":matches(ImportDeclaration, ExportNamedDeclaration, ExportAllDeclaration, ImportExpression, TSImportType)" +
            "[source.value=/" +
            pattern +
            "/], :matches(ImportExpression, TSImportType) > TemplateLiteral[expressions.length=0] > " +
            "TemplateElement[value.cooked=/" +
            pattern +
            "/]",
        message,
    };
}

// esquery requires Unicode escapes for slashes within selector regular expressions.
const absoluteImports = restrictImports("^\\u002F", "Use a relative import or the @/ alias.");
const testLibraryImports = restrictImports(
    "^(?:vitest|@vitest\\u002F[^\\u002F]+|@testing-library\\u002F[^\\u002F]+|@playwright\\u002Ftest|playwright|jsdom)(?:\\u002F|$)",
    "Production code must not import test libraries.",
);
const publicApiRules = [
    {
        selector:
            "Program > :not(ExportNamedDeclaration[source.value=/^\\.\\u002F/][specifiers.length>0])",
        message: "Public API must contain only explicit named local re-exports.",
    },
    {
        selector:
            'ExportSpecifier:matches([local.name="default"], [local.value="default"], [exported.name="default"], [exported.value="default"])',
        message: "Public API must not re-export default bindings.",
    },
];

export default tseslint.config(
    {ignores: ["dist/**", "coverage/**", "playwright-report/**", "test-results/**"]},
    js.configs.recommended,
    ...tseslint.configs.recommended,
    {
        files: ["**/*.{js,mjs,cjs,jsx,ts,tsx}"],
        languageOptions: {globals: globals.node},
        plugins: {
            "simple-import-sort": simpleImportSort,
            local: {rules: {"control-flow-braces": controlFlowBraces}},
        },
        rules: {
            "max-depth": ["error", 4],
            "local/control-flow-braces": "error",
            "simple-import-sort/imports": [
                "error",
                {
                    groups: [
                        ["^node:"],
                        ["^react(?:-dom)?(?:/|$)", "^(?:vite(?:/|$)|@vitejs/)", "^@?\\w"],
                        ["^@/"],
                        ["^\\u0000"],
                        ["^\\."],
                        [
                            "^node:.*\\u0000$",
                            "^react(?:-dom)?(?:/.*)?\\u0000$",
                            "^(?:vite(?:/.*)?|@vitejs/.*)\\u0000$",
                            "^[^\\u0000].*\\u0000$",
                        ],
                        ["^[^\\u0000].*\\.s?css(?:\\u0000)?$"],
                    ],
                },
            ],
        },
    },
    {files: ["src/**/*.{js,jsx,ts,tsx}"], languageOptions: {globals: globals.browser}},
    {
        files: ["**/*.{jsx,tsx}"],
        ...react.configs.flat.recommended,
        settings: {react: {version: reactVersion}},
        rules: {
            ...react.configs.flat.recommended.rules,
            ...react.configs.flat["jsx-runtime"].rules,
        },
    },
    {
        files: ["**/*.{ts,tsx}"],
        rules: {
            "react/prop-types": "off",
            "@typescript-eslint/consistent-type-imports": [
                "error",
                {
                    prefer: "type-imports",
                    fixStyle: "separate-type-imports",
                    disallowTypeAnnotations: false,
                },
            ],
        },
    },
    {
        files: ["src/**/*.{js,jsx,ts,tsx}", "**/*.{jsx,tsx}"],
        plugins: {"react-hooks": reactHooks},
        rules: {"react-hooks/rules-of-hooks": "error", "react-hooks/exhaustive-deps": "error"},
    },
    {
        files: sourceFiles,
        linterOptions: {noInlineConfig: true},
        rules: {"no-restricted-syntax": ["error", absoluteImports]},
    },
    {
        files: sourceFiles,
        ignores: testFiles,
        rules: {"no-restricted-syntax": ["error", absoluteImports, testLibraryImports]},
    },
    {
        files: publicApiFiles,
        rules: {
            "no-restricted-syntax": [
                "error",
                absoluteImports,
                testLibraryImports,
                ...publicApiRules,
            ],
        },
    },
    eslintConfigPrettier,
);
