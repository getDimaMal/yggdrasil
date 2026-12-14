import {useState} from "react";
import {Provider} from "@gravity-ui/uikit";
import {fireEvent, render, screen} from "@testing-library/react";
import {describe, expect, it} from "vitest";

import {defaultFilters} from "../filterGraph";
import {GraphFilters} from "../GraphFilters";

function ControlledFilters() {
    const [filters, setFilters] = useState(defaultFilters);

    return (
        <Provider theme="light" lang="ru">
            <GraphFilters
                filters={filters}
                domains={["Mathematics", "Physics"]}
                levels={["Bachelor", "Master"]}
                onChange={setFilters}
            />
            <output data-testid="filters">{JSON.stringify(filters)}</output>
        </Provider>
    );
}

describe("GraphFilters", () => {
    it("starts with an empty query and disabled reset", () => {
        render(<ControlledFilters />);

        expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe("");
        expect((screen.getByRole("button", {name: "Сбросить"}) as HTMLButtonElement).disabled).toBe(
            true,
        );
    });

    it("updates controlled search state and resets it", () => {
        render(<ControlledFilters />);
        const search = screen.getByRole("searchbox") as HTMLInputElement;
        const reset = screen.getByRole("button", {name: "Сбросить"}) as HTMLButtonElement;

        fireEvent.change(search, {target: {value: "vector"}});
        expect(JSON.parse(screen.getByTestId("filters").textContent!)).toEqual({
            ...defaultFilters,
            search: "vector",
        });
        expect(reset.disabled).toBe(false);

        fireEvent.click(reset);
        expect(search.value).toBe("");
        expect(JSON.parse(screen.getByTestId("filters").textContent!)).toEqual(defaultFilters);
        expect(reset.disabled).toBe(true);
    });
});
