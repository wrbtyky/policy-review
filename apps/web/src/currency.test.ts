import {describe, expect, it} from "vitest";
import {money, sumAmounts} from "./currency";

describe("money state", () => {
  it("distinguishes missing and explicit zero and preserves cents", () => {
    expect(money(null)).toBe("待核实");
    expect(money(0)).toBe("¥0.00");
    expect(money(12.34)).toBe("¥12.34");
    expect(sumAmounts([0.1, 0.2])).toBe(0.3);
    expect(sumAmounts([1, null])).toBeNull();
    expect(sumAmounts([])).toBeNull();
  });
});
