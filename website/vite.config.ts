import { defineConfig } from "vite";

export default defineConfig(({ command, isPreview }) => ({
  base: process.env.SITE_BASE_PATH ?? (
    command === "serve" && !isPreview ? "/" : "/games/virtuaracing-tracks/"
  ),
}));
