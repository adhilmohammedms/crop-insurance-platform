import { expect, test } from "vitest";
import { date, dateTime, groupRupees, indianNow, money, parseRupees, percent, toIndianInputs } from "./format";

test("money uses Indian grouping and shows paise only when there are any", () => {
  expect(money(15_000_000)).toBe("₹1,50,000");
  expect(money(5_000_050)).toBe("₹50,000.50");
});
test("typed amounts become whole paise", () => {
  expect(parseRupees("50,000")).toBe(5_000_000);
  expect(parseRupees("₹ 1,234.5")).toBe(123_450);
  expect(parseRupees("0.29")).toBe(29);
  for (const bad of ["", "-5", "12.345", "abc", "1e5"]) expect(parseRupees(bad)).toBeNull();
  expect(groupRupees("150000")).toBe("1,50,000");
  expect(groupRupees("1,50,000.5")).toBe("1,50,000.5");
  for (const unclear of ["1.5 lakh", "5e4", "50.000", "50000/-", "1.2.3"]) {
    expect(groupRupees(unclear)).toBe(unclear);                      // never turned into another number
    expect(parseRupees(unclear)).toBeNull();
  }
});
test("dates are shown in Indian time", () => {
  expect(date("2026-01-02")).toBe("2 Jan 2026");
  expect(dateTime("2026-01-01T20:00:00Z")).toBe("2 Jan 2026, 1:30 AM");
  expect(toIndianInputs("2026-01-01T20:00:00Z")).toEqual({ date: "2026-01-02", time: "01:30" });
  expect(indianNow().date).toMatch(/^\d{4}-\d\d-\d\d$/);
});
test("percentages", () => {
  expect(percent(32.68)).toBe("32.6%");
  expect(percent(19.97)).toBe("19.9%");                              // the limit of 20% is not reached
  expect(percent(0.04)).toBe("under 0.1%");
  expect([0, 100, 0.3, 32.1].map(percent)).toEqual(["0%", "100%", "0.3%", "32.1%"]);
  expect(percent(50)).toBe("50%");
  expect(percent(4.21)).toBe("4.2%");
});
