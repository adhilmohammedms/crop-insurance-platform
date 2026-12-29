const rupee = (digits: number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: digits, maximumFractionDigits: digits });
const [whole, exact] = [rupee(0), rupee(2)];
const zone = { timeZone: "Asia/Kolkata" } as const;
const dateFormat = new Intl.DateTimeFormat("en-IN", { ...zone, day: "numeric", month: "short", year: "numeric" });
const timeFormat = new Intl.DateTimeFormat("en-IN", { ...zone, hour: "numeric", minute: "2-digit", hour12: true });

/** paise → ₹1,50,000 */
export const money = (paise: number) => (paise % 100 ? exact : whole).format(paise / 100);
export const percent = (value: number) => `${value.toFixed(value < 10 && value % 1 ? 1 : value % 1 >= 0.05 ? 1 : 0)}%`;
export const date = (iso: string) => dateFormat.format(new Date(iso.length === 10 ? iso + "T12:00:00+05:30" : iso)).replace("Sept", "Sep");
export const time = (iso: string) => timeFormat.format(new Date(iso)).toUpperCase();
export const dateTime = (iso: string) => `${date(iso)}, ${time(iso)}`;
export const hectares = (value: number) => `${+value.toFixed(2)} ha`;
export const acres = (value: number) => `${(value * 2.47105).toFixed(1)} acres`;
export const plural = (count: number, one: string, many = one + "s") => `${count} ${count === 1 ? one : many}`;

export function ago(iso: string): string {
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 24 * 60) return `${Math.round(minutes / 60)} h ago`;
  if (minutes < 7 * 24 * 60) return plural(Math.round(minutes / 1440), "day") + " ago";
  return date(iso);
}

/** Now in India, as used by <input type="date"> and <input type="time"> */
export function indianNow(offsetDays = 0): { date: string; time: string } {
  const parts = new Intl.DateTimeFormat("en-CA", { ...zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(new Date(Date.now() + offsetDays * 86_400_000));
  const get = (type: string) => parts.find((p) => p.type === type)!.value;
  return { date: `${get("year")}-${get("month")}-${get("day")}`, time: `${get("hour")}:${get("minute")}` };
}
export const toIndianInputs = (iso: string) => {
  const moment = new Date(new Date(iso).getTime() + 330 * 60_000).toISOString();
  return { date: moment.slice(0, 10), time: moment.slice(11, 16) };
};

/** "50,000" or "50000.5" → paise, or null */
export function parseRupees(text: string): number | null {
  const plain = text.replace(/[₹,\s]/g, "");
  return /^\d{1,11}(\.\d{1,2})?$/.test(plain) ? Math.round(parseFloat(plain) * 100) : null;
}
export function groupRupees(text: string): string {
  const [head, tail] = text.replace(/[^\d.]/g, "").split(".");
  const grouped = head ? new Intl.NumberFormat("en-IN").format(Number(head.slice(0, 11))) : "";
  return tail === undefined ? grouped : `${grouped || "0"}.${tail.slice(0, 2)}`;
}
