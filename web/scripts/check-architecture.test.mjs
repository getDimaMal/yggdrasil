import {execFileSync} from "node:child_process";
import {copyFileSync, mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {dirname, join} from "node:path";
import {fileURLToPath} from "node:url";

import {ESLint} from "eslint";
import {describe, expect, it} from "vitest";

const web = fileURLToPath(new URL("../", import.meta.url));
const eslint = new ESLint({cwd: web});

async function architectureMessages(source, filePath = "src/features/sample/sample.ts") {
    const [result] = await eslint.lintText(source, {filePath});
    expect(result.messages.filter((message) => message.fatal)).toEqual([]);

    return result.messages.filter((message) => message.ruleId === "no-restricted-syntax");
}

function checkFixture(files) {
    const root = mkdtempSync(join(tmpdir(), "atlas-architecture-"));

    try {
        mkdirSync(join(root, "scripts"));
        copyFileSync(
            join(web, "scripts/check-architecture.mjs"),
            join(root, "scripts/check-architecture.mjs"),
        );
        symlinkSync(join(web, "node_modules"), join(root, "node_modules"), "junction");
        for (const [path, content] of Object.entries(files)) {
            const target = join(root, "src", path);
            mkdirSync(dirname(target), {recursive: true});
            writeFileSync(target, content);
        }

        return execFileSync(process.execPath, [join(root, "scripts/check-architecture.mjs")], {
            encoding: "utf8",
        });
    } finally {
        rmSync(root, {recursive: true, force: true});
    }
}

describe("eslint.config", () => {
    it.each([
        "import '/absolute';",
        "export {value} from '/absolute';",
        "export * from '/absolute';",
        "void import('/absolute');",
        "type Value = import('/absolute').Value;",
        "void import(`/absolute`);",
    ])("rejects absolute script imports: %s", async (source) => {
        expect(await architectureMessages(source)).not.toHaveLength(0);
    });

    it.each([
        "import {it} from 'vitest';",
        "export {it} from 'vitest';",
        "export * from '@testing-library/react';",
        "void import('jsdom');",
        "type Value = import('@playwright/test').TestInfo;",
        "void import(`vitest`);",
    ])("rejects test libraries in production: %s", async (source) => {
        expect(await architectureMessages(source)).not.toHaveLength(0);
        expect(await architectureMessages(source, "src/features/sample/tests/sample.ts")).toEqual(
            [],
        );
        expect(await architectureMessages(source, "src/features/sample/sample.test.ts")).toEqual(
            [],
        );
    });

    it.each([
        "export * from './sample';",
        "export * as sample from './sample';",
        "export {default as value} from './sample';",
        "export {value as default} from './sample';",
        "export {value} from '@/features/other';",
        "export {} from './sample';",
        "export const value = 1;",
        "const value = 1; export {value};",
        "export type {Value} from '../sample';",
    ])("rejects invalid public API syntax: %s", async (source) => {
        expect(await architectureMessages(source, "src/features/sample/index.ts")).not.toHaveLength(
            0,
        );
    });

    it("permits explicit named local value and type re-exports", async () => {
        const source = "export {value} from './sample'; export type {Value} from './sample';";
        expect(await architectureMessages(source, "src/features/sample/index.ts")).toEqual([]);
    });
});

describe("check-architecture", () => {
    const feature = {"features/sample/index.ts": "export {value} from './sample';"};

    it("allows valid public APIs and dependencies", () => {
        expect(
            checkFixture({
                ...feature,
                "features/sample/sample.ts": "export const value = 1;",
                "pages/atlas/index.ts": "export {page} from './page';",
                "pages/atlas/page.ts":
                    "import {value} from '@/features/sample'; export const page = value;",
            }),
        ).toContain("public APIs valid; no cycles");
    });

    it("rejects missing public indexes", () => {
        expect(() =>
            checkFixture({"features/sample/sample.ts": "export const value = 1;"}),
        ).toThrow();
    });

    it("rejects dependencies between sibling modules", () => {
        expect(() =>
            checkFixture({
                ...feature,
                "features/sample/sample.ts": "export {value} from '@/features/other';",
                "features/other/index.ts": "export {value} from './other';",
                "features/other/other.ts": "export const value = 1;",
            }),
        ).toThrow();
    });

    it("rejects production imports of test-only files", () => {
        expect(() =>
            checkFixture({
                ...feature,
                "features/sample/sample.ts": "export {value} from './tests/fixture';",
                "features/sample/tests/fixture.ts": "export const value = 1;",
            }),
        ).toThrow();
    });

    it("rejects cycles through type imports", () => {
        expect(() =>
            checkFixture({
                "core/first.ts":
                    "import type {Second} from './second'; export type First = {second: Second};",
                "core/second.ts":
                    "import type {First} from './first'; export type Second = {first: First};",
            }),
        ).toThrow();
    });

    it("rejects forbidden SCSS dependencies", () => {
        expect(() =>
            checkFixture({
                ...feature,
                "features/sample/sample.ts": "export const value = 1;",
                "features/sample/sample.scss": "@use '@/features/other/styles';",
                "features/other/index.ts": "",
                "features/other/styles.scss": ".root {color: red;}",
            }),
        ).toThrow();
    });
});
