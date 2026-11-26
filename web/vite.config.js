import { defineConfig } from "vite";
import fs from "node:fs";
import path from "node:path";

export default defineConfig({
  appType: "mpa",
  plugins: [
    {
      name: "pbf-tiles-404-and-mime",
      configureServer(server) {
        server.middlewares.use((req, res, next) => {
          const urlPath = req.url?.split("?")[0] || "";
          if (urlPath.startsWith("/data/tiles/") && urlPath.endsWith(".pbf")) {
            const fullPath = path.join(server.config.publicDir, urlPath);
            if (!fs.existsSync(fullPath)) {
              res.statusCode = 404;
              res.end();
              return;
            }
            res.setHeader("Content-Type", "application/x-protobuf");
          }
          next();
        });
      },
    },
  ],
});
