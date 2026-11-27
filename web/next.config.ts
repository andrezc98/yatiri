import path from "node:path";
import type { NextConfig } from "next";

// root = repo, so the demo page can read ../scripts/scenarios.json (shared with the e2e runner)
const config: NextConfig = { turbopack: { root: path.join(__dirname, "..") } };
export default config;
