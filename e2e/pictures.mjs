// Test pictures, drawn on the spot.
import { randomInt } from "node:crypto";
import { deflateSync } from "node:zlib";

const table = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
const crc = (b) => { let c = 0xffffffff; for (const x of b) c = table[(c ^ x) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
function chunk(type, data) {
  const body = Buffer.concat([Buffer.from(type), data]), size = Buffer.alloc(4), sum = Buffer.alloc(4);
  size.writeUInt32BE(data.length); sum.writeUInt32BE(crc(body));
  return Buffer.concat([size, body, sum]);
}
export function png(width, height, colour) {
  const rows = Buffer.alloc((width * 3 + 1) * height);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) rows.set(colour(x, y), y * (width * 3 + 1) + 1 + x * 3);
  const head = Buffer.alloc(13);
  head.writeUInt32BE(width, 0); head.writeUInt32BE(height, 4); head.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([Buffer.from("89504e470d0a1a0a", "hex"), chunk("IHDR", head), chunk("IDAT", deflateSync(rows, { level: 1 })), chunk("IEND", Buffer.alloc(0))]);
}
const noise = () => randomInt(0, 60);
export const photo = (name = "photo.png") => ({ name, mimeType: "image/png", buffer: png(320, 240, (_, y) => (y < 90 ? [150 + noise(), 180, 200] : [90, 110 + noise(), 60])) });
/** The stand-in model reads blue as flood and green as crop. */
export const aerial = (flood) => { const mark = randomInt(0, 255); return { name: "drone.png", mimeType: "image/png", buffer: png(600, 600, (x, y) => (x + y === 0 ? [60, 150, mark] : x < 600 * flood ? [40, 60, 200] : [60, 150, 60])) }; };
