import { expect, test } from "vitest";
import { date, dateTime, estimate, floodRange, groupRupees, indianNow, money, parseRupees, toIndianInputs } from "./format";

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
test("the flood share is shown as a range of 5 points", () => {
  expect(estimate(44.74)).toBe("40–45%");
  expect([0, 0.04, 4.99, 5, 32.68, 99.9, 100].map(estimate)).toEqual(["0%", "0–5%", "0–5%", "5–10%", "30–35%", "95–100%", "95–100%"]);
  expect([estimate(19.97), estimate(20)]).toEqual(["15–20%", "20–25%"]);   // the limit of 20% is not reached, then it is
  for (let bps = 1; bps <= 10000; bps++) {                                   // two decimals, as the server sends them
    const [from, to] = floodRange(bps / 100);
    expect(to - from === 5 && from % 5 === 0 && from * 100 <= bps && (bps < to * 100 || bps === 10000)).toBe(true);
  }
});
