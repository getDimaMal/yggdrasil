import {GraphPO} from "@gravity-ui/graph/playwright";
import {expect, test} from "@playwright/test";

import {map} from "./atlas.fixture";

import type {TMultipointConnection} from "@gravity-ui/graph";
import type {Page} from "@playwright/test";

test.beforeEach(async ({page}) => {
    await page.route(/\/assets\/graph-[^/]+\.json$/, (route) => route.fulfill({json: map}));
});

async function openGraph(page: Page) {
    await page.goto("/");
    const graph = new GraphPO(page.getByRole("region", {name: "Граф академической карты"}));
    await graph.waitForReady();
    await expect.poll(() => graph.block("linear").exists()).toBe(true);
    return graph;
}

test("arranges nodes in columns and spaced level bands with labels on the left", async ({page}) => {
    const graph = await openGraph(page);
    const bands = graph.root.getByTestId("graph-level-band");
    const labels = graph.root.getByTestId("graph-level-label");
    await expect(labels).toHaveText(["Без уровня", "Foundation", "Bachelor", "Master"]);

    const [math, matrices, linear, vectors, eigen, analysis, limits, spectral, quantum] =
        await Promise.all(
            [
                "math",
                "matrices",
                "linear",
                "vectors",
                "eigen",
                "analysis",
                "limits",
                "spectral",
                "quantum",
            ].map((id) => graph.block(id).getGeometry()),
        );
    expect(vectors.x).toBe(linear.x);
    expect(analysis.x).toBe(linear.x);
    expect(quantum.x).toBeGreaterThan(linear.x);
    const topicPitch = vectors.y - linear.y;
    expect(eigen.y - vectors.y).toBe(topicPitch);
    expect(limits.y - analysis.y).toBe(topicPitch);
    expect(analysis.y - eigen.y).toBeGreaterThan(topicPitch);

    const bandRects = await bands.evaluateAll((elements) =>
        elements.map((element) => ({rect: element.getBoundingClientRect().toJSON()})),
    );
    const labelRights = await labels.evaluateAll((elements) =>
        elements.map((element) => element.getBoundingClientRect().right),
    );
    const graphOrigin = await graph.root.evaluate((element) =>
        element.getBoundingClientRect().toJSON(),
    );
    const camera = await graph.camera().getState();
    for (const [index, block] of [math, matrices, linear, spectral].entries()) {
        const {rect} = bandRects[index];
        const centerY = graphOrigin.y + camera.y + (block.y + block.height / 2) * camera.scale;
        expect(centerY).toBeGreaterThan(rect.top);
        expect(centerY).toBeLessThan(rect.bottom);
        expect(labelRights[index]).toBeLessThan(graphOrigin.x + camera.x + block.x * camera.scale);
        if (index > 0) {
            expect(rect.top).toBeGreaterThan(bandRects[index - 1].rect.bottom);
        }
    }
});

test("routes hierarchy through horizontal and vertical segments and keeps prerequisites dashed", async ({
    page,
}) => {
    const graph = await openGraph(page);
    for (const id of [
        "contains:linear:eigen",
        "contains:eigen:spectral",
        "contains:physics:units",
    ]) {
        const connection = (await graph.connection(id).getState()) as TMultipointConnection | null;
        const points = connection?.points ?? [];
        expect(connection?.dashed).toBe(false);
        expect(points.length).toBeGreaterThan(2);
        for (const [index, point] of points.slice(1).entries()) {
            const previous = points[index];
            expect(point.x === previous.x || point.y === previous.y).toBe(true);
        }
    }
    await expect
        .poll(() => graph.connection("prerequisite:motion:eigen").getState())
        .toMatchObject({dashed: true, sourceBlockId: "motion", targetBlockId: "eigen"});
});

test("highlights the chosen branch and direct prerequisites without moving the camera", async ({
    page,
}) => {
    const graph = await openGraph(page);
    const cameraBefore = await graph.camera().getState();
    const blockBefore = await graph.block("eigen").getGeometry();
    await graph.block("eigen").click();

    await expect(page.getByRole("heading", {name: "Eigenvalues"})).toBeVisible();
    await expect.poll(() => graph.getSelectedBlockIds()).toEqual(["eigen"]);
    for (const id of ["math", "linear", "spectral", "matrices", "motion"]) {
        await expect
            .poll(() => graph.block(id).getState())
            .toMatchObject({meta: {appearance: "related"}});
    }
    for (const id of ["vectors", "analysis", "physics", "states"]) {
        await expect
            .poll(() => graph.block(id).getState())
            .toMatchObject({meta: {appearance: "muted"}});
    }
    for (const id of [
        "contains:math:linear",
        "contains:linear:eigen",
        "contains:eigen:spectral",
        "prerequisite:matrices:eigen",
        "prerequisite:motion:eigen",
    ]) {
        await expect.poll(() => graph.connection(id).isSelected()).toBe(true);
    }
    await expect.poll(() => graph.connection("prerequisite:eigen:states").isSelected()).toBe(false);
    expect(await graph.camera().getState()).toEqual(cameraBefore);
    expect(await graph.block("eigen").getGeometry()).toEqual(blockBefore);

    await graph.clickAt({x: blockBefore.x - 156, y: blockBefore.y});
    await expect.poll(() => graph.getSelectedBlockIds()).toEqual([]);
    await expect.poll(() => graph.connection("prerequisite:motion:eigen").isSelected()).toBe(false);
    await expect
        .poll(() => graph.block("analysis").getState())
        .toMatchObject({meta: {appearance: "normal"}});
});

function sampleBlockColors(graph: GraphPO, id: string) {
    return graph.evaluate((instance, blockId) => {
        const block = instance.api.getBlockById(blockId);
        const canvas = instance.getGraphCanvas();
        const context = canvas.getContext("2d");
        if (!block || !context) {
            throw new Error(`Cannot sample colors for ${blockId}`);
        }
        const {width, height} = instance.cameraService.getCameraState();
        const sample = (x: number, y: number) => {
            const [screenX, screenY] = instance.cameraService.getAbsoluteXY(x, y);
            return Array.from(
                context.getImageData(
                    (screenX * canvas.width) / width,
                    (screenY * canvas.height) / height,
                    1,
                    1,
                ).data,
            );
        };
        return {
            fill: sample(block.x + block.width - 28, block.y + 6),
            marker: sample(block.x + block.width - 8, block.y + block.height / 2),
        };
    }, id);
}

test("renders discipline and topic styles before and during branch selection", async ({page}) => {
    const graph = await openGraph(page);
    const legend = page.getByRole("list", {name: "Типы узлов"});
    await expect(legend.getByRole("listitem")).toHaveText(["Дисциплина", "Тема"]);

    await expect
        .poll(() => sampleBlockColors(graph, "linear"))
        .toEqual({fill: [217, 233, 245, 255], marker: [85, 122, 151, 255]});
    await expect
        .poll(() => sampleBlockColors(graph, "spectral"))
        .toEqual({fill: [255, 255, 255, 255], marker: [255, 255, 255, 255]});

    await graph.block("eigen").click();
    await expect
        .poll(() => sampleBlockColors(graph, "linear"))
        .toEqual({fill: [215, 234, 250, 255], marker: [85, 122, 151, 255]});
    await expect
        .poll(() => sampleBlockColors(graph, "spectral"))
        .toEqual({fill: [230, 243, 235, 255], marker: [230, 243, 235, 255]});
});

test("keeps the filtered level and safely renders a single node at high zoom", async ({page}) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const graph = await openGraph(page);
    await graph.block("eigen").click();
    await page.getByRole("combobox", {name: "Уровень"}).click();
    await page.getByRole("option", {name: "Master", exact: true}).click();

    await expect(graph.root.getByTestId("graph-level-label")).toHaveText(["Master"]);
    await expect.poll(() => graph.block("eigen").exists()).toBe(false);
    await expect.poll(() => graph.getSelectedBlockIds()).toEqual([]);
    await expect
        .poll(() => graph.block("spectral").getState())
        .toMatchObject({meta: {appearance: "normal"}});
    const camera = graph.camera();
    await page.getByRole("button", {name: "Увеличить"}).click();
    expect((await camera.getState()).scale).toBeGreaterThan(0.7);
    await graph.block("spectral").click();
    await expect(page.getByRole("heading", {name: "Spectral decomposition"})).toBeVisible();
    expect(errors).toEqual([]);
});

test("keeps filters, search, and the selected node when switching between graph and table", async ({
    page,
}) => {
    const graph = await openGraph(page);
    const domain = page.getByRole("combobox", {name: "Область"});
    const level = page.getByRole("combobox", {name: "Уровень"});
    const search = page.getByRole("searchbox");
    const graphOption = page.getByRole("radio", {name: "Граф", exact: true});
    const tableOption = page.getByRole("radio", {name: "Таблица", exact: true});
    const table = page.getByRole("table", {name: "Узлы академической карты"});

    await domain.click();
    await page.getByRole("option", {name: "Mathematics", exact: true}).click();
    await level.click();
    await page.getByRole("option", {name: "Bachelor", exact: true}).click();
    await search.fill("  EiGeN  ");
    await expect.poll(() => graph.block("linear").exists()).toBe(false);
    await graph.block("eigen").click();
    await expect.poll(() => graph.getSelectedBlockIds()).toEqual(["eigen"]);

    await tableOption.press("Space");
    await expect(tableOption).toBeChecked();
    await expect(graph.root).toHaveCount(0);
    await expect(table.locator("tbody").getByRole("row")).toHaveCount(1);
    await expect(
        table
            .getByRole("row", {name: /Eigenvalues/})
            .getByRole("cell")
            .first(),
    ).toHaveCSS("background-color", "rgb(232, 244, 237)");
    await expect(page.getByRole("heading", {name: "Eigenvalues", exact: true})).toBeVisible();
    await expect(search).toHaveValue("  EiGeN  ");
    await expect(domain).toContainText("Mathematics");
    await expect(level).toContainText("Bachelor");

    await graphOption.press("Space");
    await expect(graphOption).toBeChecked();
    await graph.waitForReady();
    await expect.poll(() => graph.getSelectedBlockIds()).toEqual(["eigen"]);
    await expect(search).toHaveValue("  EiGeN  ");

    await tableOption.press("Space");
    await search.clear();
    await expect(table.locator("tbody").getByRole("row")).toHaveCount(5);
    await table.getByRole("button", {name: "Limits", exact: true}).click();
    await graphOption.press("Space");
    await graph.waitForReady();
    await expect.poll(() => graph.getSelectedBlockIds()).toEqual(["limits"]);
    await expect.poll(() => graph.block("motion").exists()).toBe(false);
    await expect.poll(() => graph.block("spectral").exists()).toBe(false);
    await expect(page.getByRole("heading", {name: "Limits", exact: true})).toBeVisible();
});

test("searches by name and ID, shows an empty result in both views, and resets filters", async ({
    page,
}) => {
    const graph = await openGraph(page);
    const search = page.getByRole("searchbox");
    const table = page.getByRole("table", {name: "Узлы академической карты"});
    const empty = page.getByRole("heading", {name: "Узлы не найдены"});

    await search.fill("  SpEcTrAl  ");
    await expect.poll(() => graph.block("spectral").exists()).toBe(true);
    await expect.poll(() => graph.block("eigen").exists()).toBe(false);
    await page.getByRole("radio", {name: "Таблица", exact: true}).press("Space");

    await search.fill("  MaTrIcEs  ");
    await expect(table.locator("tbody").getByRole("row")).toHaveCount(1);
    await expect(table.getByRole("button", {name: "Matrix notation", exact: true})).toBeVisible();

    await search.fill("no-matching-node");
    await expect(empty).toBeVisible();
    await expect(table).toHaveCount(0);
    await expect(page.getByText(`Узлы 0 из ${map.nodes.length}`, {exact: true})).toBeVisible();
    await page.getByRole("radio", {name: "Граф", exact: true}).press("Space");
    await expect(empty).toBeVisible();
    await expect(graph.root).toHaveCount(0);

    await page.getByRole("button", {name: "Сбросить", exact: true}).click();
    await expect(search).toHaveValue("");
    await expect(empty).toHaveCount(0);
    await graph.waitForReady();
    await expect.poll(() => graph.block("linear").exists()).toBe(true);
    await expect(
        page.getByText(`Узлы ${map.nodes.length} из ${map.nodes.length}`, {exact: true}),
    ).toBeVisible();
});

test("keeps the Atlas layout usable on a narrow viewport", async ({page}) => {
    await page.setViewportSize({width: 600, height: 900});
    await openGraph(page);
    const filters = page.getByRole("group", {name: "Фильтры карты"});
    const graph = page.getByRole("region", {name: "Граф академической карты"});
    const details = page.getByRole("complementary", {name: "Карточка узла"});
    const search = page.getByRole("searchbox");
    const domain = page.getByRole("combobox", {name: "Область"});

    const [filterBox, searchBox, domainBox, graphBox, detailsBox] = await Promise.all(
        [filters, search, domain, graph, details].map((element) => element.boundingBox()),
    );
    expect(searchBox!.width).toBeGreaterThan(domainBox!.width);
    expect(domainBox!.y).toBeGreaterThan(searchBox!.y);
    expect(graphBox!.y).toBeGreaterThan(filterBox!.y);
    expect(detailsBox!.y).toBeGreaterThan(graphBox!.y + graphBox!.height);
    await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
        .toBeLessThanOrEqual(600);
});

test("allows retrying a failed map load", async ({page}) => {
    let attempts = 0;
    await page.route(/\/assets\/graph-[^/]+\.json$/, (route) => {
        attempts += 1;
        return attempts === 1 ? route.fulfill({status: 503}) : route.fulfill({json: map});
    });

    await page.goto("/");
    await expect(page.getByText("Не удалось загрузить карту")).toBeVisible();
    await expect(page.getByText("Файл карты недоступен (HTTP 503).")).toBeVisible();
    await page.getByRole("button", {name: "Повторить"}).click();

    const graph = new GraphPO(page.getByRole("region", {name: "Граф академической карты"}));
    await graph.waitForReady();
    await expect.poll(() => graph.block("linear").exists()).toBe(true);
    expect(attempts).toBe(2);
});
