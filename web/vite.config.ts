import {fileURLToPath} from 'node:url';

import react from '@vitejs/plugin-react';
import {defineConfig} from 'vite';

export default defineConfig({
    base: './',
    publicDir: false,
    plugins: [react()],
    resolve: {
        alias: {'@': fileURLToPath(new URL('./src', import.meta.url))},
    },
    server: {
        fs: {
            allow: [
                fileURLToPath(new URL('.', import.meta.url)),
                fileURLToPath(new URL('../knowledge/', import.meta.url)),
            ],
        },
    },
});
