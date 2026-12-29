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
});
test("dates are shown in Indian time", () => {
  expect(date("2026-01-02")).toBe("2 Jan 2026");
  expect(dateTime("2026-01-01T20:00:00Z")).toBe("2 Jan 2026, 1:30 AM");
  expect(toIndianInputs("2026-01-01T20:00:00Z")).toEqual({ date: "2026-01-02", time: "01:30" });
  expect(indianNow().date).toMatch(/^\d{4}-\d\d-\d\d$/);
});
test("percentages", () => {
  expect(percent(32.68)).toBe("32.7%");
  expect(percent(50)).toBe("50%");
  expect(percent(4.21)).toBe("4.2%");
});
