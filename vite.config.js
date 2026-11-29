import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  // 相对路径产物，dist 可直接部署到 wkeeli.cn/plan/ 之类的子路径
  base: "./",
  build: {
    rollupOptions: {
      input: {
        index: fileURLToPath(new URL("./index.html", import.meta.url)),
        login: fileURLToPath(new URL("./login.html", import.meta.url)),
      },
      // 固定产物名，便于后端 404 页引用样式、也方便排查
      output: {
        entryFileNames: "assets/[name].js",
        chunkFileNames: "assets/[name].js",
        assetFileNames: "assets/[name][extname]",
      },
    },
  },
  // 本地开发时把接口转发给 Python 后端
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8130",
      "/login": "http://127.0.0.1:8130",
      "/logout": "http://127.0.0.1:8130",
    },
  },
});
