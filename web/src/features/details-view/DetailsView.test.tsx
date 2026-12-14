import {Provider} from "@gravity-ui/uikit";
import {fireEvent, render, screen} from "@testing-library/react";
import {describe, expect, it, vi} from "vitest";

import {DetailsView} from "./DetailsView";

import type {DetailsViewData} from "./DetailsView";

const data: DetailsViewData = {
    id: "vectors",
    name: "Vector spaces",
    description: "Vector space definition",
    outsideSelection: true,
    facts: [{label: "Область", value: "Mathematics"}],
    related: [{edgeId: "related", id: "linear", name: "Linear algebra", relation: "Родитель"}],
};

describe("DetailsView", () => {
    it("shows the empty selection without a close button", () => {
        render(
            <Provider theme="light" lang="ru">
                <DetailsView data={undefined} onSelect={vi.fn()} />
            </Provider>,
        );

        expect(screen.getByText("Выберите узел на графе или строку в таблице.")).toBeTruthy();
        expect(screen.queryByRole("button", {name: "Закрыть карточку узла"})).toBeNull();
    });

    it("renders selection facts and notifies the owner about navigation and closing", () => {
        const onSelect = vi.fn();
        render(
            <Provider theme="light" lang="ru">
                <DetailsView data={data} onSelect={onSelect} />
            </Provider>,
        );

        expect(screen.getByRole("heading", {name: "Vector spaces"})).toBeTruthy();
        expect(screen.getByText("Mathematics")).toBeTruthy();
        expect(screen.getByText("Вне текущей выборки")).toBeTruthy();
        expect(screen.getByText("Vector space definition")).toBeTruthy();

        fireEvent.click(screen.getByRole("button", {name: "Linear algebra"}));
        fireEvent.click(screen.getByRole("button", {name: "Закрыть карточку узла"}));
        expect(onSelect.mock.calls).toEqual([["linear"], [null]]);
    });

    it("shows fallbacks for missing description and relations", () => {
        render(
            <Provider theme="light" lang="ru">
                <DetailsView
                    data={{...data, description: "", related: [], outsideSelection: false}}
                    onSelect={vi.fn()}
                />
            </Provider>,
        );

        expect(screen.getByText("Описание отсутствует.")).toBeTruthy();
        expect(screen.getByText("У этого узла нет связей.")).toBeTruthy();
        expect(screen.queryByText("Вне текущей выборки")).toBeNull();
    });
});
