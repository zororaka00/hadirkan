import { defineConfig } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

export default defineConfig({
  testMatch: 'portal.spec.mjs',
  outputDir: join(tmpdir(), 'hadirkan-smoke-' + process.pid),
  timeout: 45000,
  use: { baseURL: process.env.SMOKE_URL }
});
