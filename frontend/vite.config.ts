// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { fileURLToPath } from 'node:url';
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import svgr from 'vite-plugin-svgr';
import { defineConfig } from 'vitest/config';

import { en } from './lib/i18n/catalog.ts';

const root = fileURLToPath(new URL('.', import.meta.url));

const sortedCatalog = () =>
	Object.fromEntries(Object.entries(en).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));

export default defineConfig({
	// Relative asset URLs: the app is served under the Hopsworks app proxy at
	// /hopsworks-api/pythonapp/<project>/<app>/, a prefix only known at runtime.
	base: './',
	plugins: [
		react(),
		tailwindcss(),
		svgr({ include: '**/*.svg', svgrOptions: { exportType: 'default' } }),
		{
			// The English catalog, for the translate job and GET api/ui/messages,
			// which read it from the installed package.
			name: 'ui-catalog',
			generateBundle() {
				this.emitFile({
					type: 'asset',
					fileName: 'i18n/en.json',
					source: `${JSON.stringify(sortedCatalog(), null, '\t')}\n`,
				});
			},
		},
	],
	resolve: {
		alias: { '@': root },
	},
	build: {
		outDir: fileURLToPath(new URL('../auto_ontology/server/static', import.meta.url)),
		emptyOutDir: true,
	},
	server: {
		port: 3000,
		proxy: {
			'/api': 'http://127.0.0.1:3001',
		},
	},
	test: {
		environment: 'jsdom',
		include: ['**/*.test.{ts,tsx}'],
		exclude: ['node_modules/**'],
	},
});
