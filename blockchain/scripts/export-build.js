// Writes build/contracts.json (ABI + bytecode), which the backend uses to deploy and call the
// contracts. It is committed so nobody needs a Solidity compiler to run the project.
//   node scripts/export-build.js           write the file
//   node scripts/export-build.js --check   fail if the committed file is out of date (used in CI)
const fs = require("fs");
const path = require("path");

const names = ["TestRupee", "PolicyRegistry", "PayoutVault", "ClaimManager"];
const root = path.join(__dirname, "..");
const out = {};
for (const name of names) {
  const file = path.join(root, "artifacts", "contracts", `${name}.sol`, `${name}.json`);
  const { abi, bytecode } = JSON.parse(fs.readFileSync(file, "utf8"));
  out[name] = { abi, bytecode };
}
const target = path.join(root, "build", "contracts.json");
const text = JSON.stringify(out, null, 1) + "\n";
if (process.argv.includes("--check")) {
  const same = fs.existsSync(target) && fs.readFileSync(target, "utf8").replace(/\r\n/g, "\n") === text;
  console.log(same ? "build/contracts.json is up to date" : "build/contracts.json is OUT OF DATE: run npm run build");
  process.exit(same ? 0 : 1);
}
fs.mkdirSync(path.dirname(target), { recursive: true });
fs.writeFileSync(target, text);
console.log(`wrote ${target} (${(text.length / 1024).toFixed(0)} KB)`);
