import js from '@eslint/js';
import eslintConfigPrettier from 'eslint-config-prettier';
import react from 'eslint-plugin-react';
import reactHooks from 'eslint-plugin-react-hooks';
import globals from 'globals';
import tseslint from 'typescript-eslint';

export default tseslint.config(
    {ignores: ['dist/**', 'coverage/**', 'playwright-report/**', 'test-results/**']},
    js.configs.recommended,
    ...tseslint.configs.recommended,
    {
        files: ['**/*.{js,mjs,cjs,jsx,ts,tsx}'],
        languageOptions: {globals: globals.node},
    },
    {
        files: ['src/**/*.{js,jsx,ts,tsx}'],
        languageOptions: {globals: globals.browser},
    },
    {
        files: ['**/*.{jsx,tsx}'],
        ...react.configs.flat.recommended,
        settings: {react: {version: 'detect'}},
        rules: {
            ...react.configs.flat.recommended.rules,
            ...react.configs.flat['jsx-runtime'].rules,
        },
    },
    {
        files: ['**/*.{ts,tsx}'],
        rules: {'react/prop-types': 'off'},
    },
    {
        files: ['src/**/*.{js,jsx,ts,tsx}'],
        plugins: {'react-hooks': reactHooks},
        rules: {
            'react-hooks/rules-of-hooks': 'error',
            'react-hooks/exhaustive-deps': 'error',
        },
    },
    eslintConfigPrettier,
);
