import { defineConfig } from "vitest/config";
import path from "node:path";

export default defineConfig({
  test: {
    environment: "jsdom",
    globals: false,
    testTimeout: 20_000,
    // vitest's default include matches **/*.spec.ts, which would sweep up
    // the Playwright specs in e2e/ and run them under jsdom, where
    // `test.describe` is not vitest's and the whole file errors. The two
    // runners have to be told where the boundary is.
    include: ["tests/**/*.{test,spec}.{ts,tsx}"],
  },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "."),
    },
  },
});
