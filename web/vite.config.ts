import {fileURLToPath} from 'node:url';

import react from '@vitejs/plugin-react';
import {defineConfig} from 'vite';

export default defineConfig({
    base: './',
    publicDir: false,
    plugins: [react()],
    server: {
        fs: {
            allow: [
                fileURLToPath(new URL('.', import.meta.url)),
                fileURLToPath(new URL('../knowledge/', import.meta.url)),
            ],
        },
    },
});
