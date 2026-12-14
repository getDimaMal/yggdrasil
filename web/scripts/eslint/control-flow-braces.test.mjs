import {fileURLToPath} from "node:url";

import {ESLint} from "eslint";
import {describe, expect, it} from "vitest";

const eslint = new ESLint({cwd: fileURLToPath(new URL("../../", import.meta.url))});

async function guardMessages(source) {
    const [result] = await eslint.lintText(source, {filePath: "src/guard.ts"});
    expect(result.messages.filter((message) => message.fatal)).toEqual([]);

    return result.messages.filter((message) => message.ruleId === "local/control-flow-braces");
}

describe("control-flow-braces", () => {
    it.each([
        "function check(ok: boolean) { if (!ok) return; }",
        "function check(ok: boolean) { if (!ok) throw new Error(); }",
        "while (true) { if (true) break; }",
        "for (const value of []) { if (value) continue; }",
        "function check(ok: boolean) { if (!ok) { return; } }",
        "if (true) { work(); } else if (false) { work(); } else { work(); }",
        "if (\ntrue\n) { work(); }",
    ])("accepts %s", async (source) => {
        expect(await guardMessages(source)).toEqual([]);
    });

    it.each([
        "if (true) work();",
        "if (true) value = 1;",
        "function check(ok: boolean) { if (!ok)\nreturn; }",
        "function check(ok: boolean) { if (\n!ok\n) return; }",
        "function check(ok: boolean) { if (!ok) return; else { work(); } }",
        "function check(ok: boolean) { if (ok) { work(); } else if (!ok) return; }",
        "if (true) { work(); } else work();",
        "for (const value of []) continue;",
        "for (const key in {}) break;",
        "for (;;) break;",
        "while (true) break;",
        "do work(); while (false);",
    ])("rejects %s", async (source) => {
        expect(await guardMessages(source)).not.toHaveLength(0);
    });
});
