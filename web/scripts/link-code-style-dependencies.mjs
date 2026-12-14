import {lstatSync, realpathSync, symlinkSync} from "node:fs";
import {dirname, relative} from "node:path";
import {fileURLToPath} from "node:url";

const dependencies = fileURLToPath(new URL("../node_modules", import.meta.url));
const link = fileURLToPath(new URL("../../examples/code-style/node_modules", import.meta.url));
const existing = lstatSync(link, {throwIfNoEntry: false});

if (!existing) {
    const windows = process.platform === "win32";
    const target = windows ? dependencies : relative(dirname(link), dependencies);

    symlinkSync(target, link, windows ? "junction" : "dir");
} else if (!existing.isSymbolicLink() || realpathSync(link) !== realpathSync(dependencies)) {
    throw new Error("Code style examples: node_modules exists and does not link to web/node_modules.");
}
