import {defineConfig} from '@playwright/test';

const baseURL = 'http://127.0.0.1:4179';

export default defineConfig({
    testDir: './tests',
    testMatch: '**/*.e2e.spec.ts',
    forbidOnly: Boolean(process.env.CI),
    use: {
        baseURL,
        browserName: 'chromium',
        channel: process.env.PLAYWRIGHT_BROWSER_CHANNEL,
        viewport: {width: 1400, height: 950},
        trace: 'retain-on-failure',
    },
    webServer: {
        command: 'npm run preview -- --host 127.0.0.1 --port 4179 --strictPort',
        url: baseURL,
    },
});
