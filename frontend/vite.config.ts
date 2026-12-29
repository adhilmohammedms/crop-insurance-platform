import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = process.env.API_URL ?? "http://127.0.0.1:8080";

export default defineConfig({
  plugins: [
    react(),
    {
      // the officer portal is a second page with its own routes
      name: "officer-routes",
      configureServer(server) {
        server.middlewares.use((req, _res, next) => {
          if (req.url && /^\/officer(\/[^.]*)?(\?.*)?$/.test(req.url)) req.url = "/officer/index.html";
          next();
        });
      },
    },
    {
      // the service worker gets the list of files the farmer app needs, so it opens without internet
      name: "service-worker",
      apply: "build",
      generateBundle(_, bundle) {
        const wanted = new Set<string>();
        const follow = (name: string) => {
          const chunk = bundle[name];
          if (!chunk || wanted.has(name)) return;
          wanted.add(name);
          if (chunk.type === "chunk") [...chunk.imports, ...chunk.dynamicImports, ...(chunk.viteMetadata?.importedCss ?? [])].forEach(follow);
        };
        for (const chunk of Object.values(bundle)) if (chunk.type === "chunk" && chunk.isEntry && chunk.name === "farmer") follow(chunk.fileName);
        for (const name of Object.keys(bundle)) if (/(mukta-latin|anek-latin-latin).*\.woff2$/.test(name)) wanted.add(name);
        const files = [...wanted].sort().map((name) => "/" + name);
        files.push("/icons/icon.svg", "/icons/icon-192.png", "/icons/badge.png", "/manifest.webmanifest");
        const source = readFileSync("src/farmer/sw.js", "utf8");
        const version = createHash("sha256").update(source + files.join()).digest("hex").slice(0, 12);
        this.emitFile({ type: "asset", fileName: "sw.js", source: source.replace("__VERSION__", version).replace("__ASSETS__", JSON.stringify(files)) });
      },
    },
  ],
  build: { rollupOptions: { input: { farmer: "index.html", officer: "officer/index.html" } }, target: "es2022", assetsInlineLimit: 0 },
  server: { proxy: { "/api": api } },
});
