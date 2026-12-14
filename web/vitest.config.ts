import {defineConfig, mergeConfig} from 'vitest/config';

import viteConfig from './vite.config.ts';

export default mergeConfig(
    viteConfig,
    defineConfig({
        test: {
            globals: false,
            projects: [
                {
                    extends: true,
                    test: {
                        name: 'node',
                        include: ['src/**/*.test.{ts,js}', 'scripts/**/*.test.mjs'],
                        environment: 'node',
                    },
                },
                {
                    extends: true,
                    test: {
                        name: 'jsdom',
                        include: ['src/**/*.test.{tsx,jsx}'],
                        environment: 'jsdom',
                        setupFiles: ['./vitest.setup.ts'],
                    },
                },
            ],
            server: {
                deps: {inline: [/@gravity-ui\//]},
            },
        },
    }),
);
