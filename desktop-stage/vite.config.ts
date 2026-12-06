import fs from "node:fs";
import path from "node:path";
import { defineConfig, type Plugin } from "vite";

function resolveLocalYunaVrm(): string | null {
  const candidates = [
    process.env.YUNA_VRM_PATH,
    "D:\\YUNA-VTuber\\avatar\\assets\\aura_v0\\yuna.vrm",
    path.resolve(__dirname, "../../YUNA-VTuber/avatar/assets/aura_v0/yuna.vrm"),
  ].filter((p): p is string => Boolean(p && p.trim()));

  for (const candidate of candidates) {
    if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
      return candidate;
    }
  }
  return null;
}

function localVrmPlugin(): Plugin {
  const serveVrm = (
    req: { url?: string },
    res: { statusCode: number; setHeader: (k: string, v: string) => void; end: (b?: unknown) => void },
    next: () => void
  ) => {
    const cleanUrl = (req.url ?? "").split("?")[0];
    if (cleanUrl !== "/yuna.vrm" && cleanUrl !== "/api/avatar/yuna.vrm") {
      next();
      return;
    }
    const vrmFile = resolveLocalYunaVrm();
    if (!vrmFile) {
      res.statusCode = 404;
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ error: "yuna.vrm not found" }));
      return;
    }
    res.statusCode = 200;
    res.setHeader("Content-Type", "model/gltf-binary");
    res.setHeader("Cache-Control", "no-store");
    fs.createReadStream(vrmFile).pipe(res as unknown as NodeJS.WritableStream);
  };

  return {
    name: "yuna-local-vrm-middleware",
    configureServer(server) {
      server.middlewares.use(serveVrm);
    },
    configurePreviewServer(server) {
      server.middlewares.use(serveVrm);
    },
  };
}

export default defineConfig({
  plugins: [localVrmPlugin()],
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
    watch: {
      ignored: ["**/src-tauri/**"],
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    target: ["es2022", "chrome105", "safari13"],
    chunkSizeWarningLimit: 900,
  },
});
