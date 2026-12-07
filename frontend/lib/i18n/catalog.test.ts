// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

import { NAMESPACES, en } from './catalog';

// Vitest runs from the frontend's root.
const FRONTEND = process.cwd();
const SKIPPED = new Set(['node_modules', 'coverage', 'test']);

const sources = (directory: string): string[] =>
	readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
		if (entry.name.startsWith('.') || SKIPPED.has(entry.name)) return [];
		const path = join(directory, entry.name);
		if (entry.isDirectory()) return sources(path);
		return /\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) ? [path] : [];
	});

describe('the English catalog', () => {
	it('is every file of en/, each key named after its file', () => {
		const files = readdirSync(join(FRONTEND, 'lib/i18n/en'))
			.filter((name) => name.endsWith('.json'))
			.map((name) => name.replace(/\.json$/, ''));
		expect(Object.keys(NAMESPACES).sort()).toEqual(files.sort());
		for (const [namespace, entries] of Object.entries(NAMESPACES)) {
			const strays = Object.keys(entries).filter((key) => !key.startsWith(`${namespace}.`));
			expect(strays, namespace).toEqual([]);
		}
	});

	it('holds texts whose braces are placeholders, and plurals of the two English forms', () => {
		const wrong = Object.entries(en).flatMap(([key, message]) => {
			const texts = typeof message === 'string' ? [message] : Object.values(message);
			const forms = typeof message === 'string' ? null : Object.keys(message).sort();
			const braces = texts.some(
				(text) =>
					(text.match(/[{}]/g) ?? []).length !==
					2 * (text.match(/\{\w+\}/g) ?? []).length,
			);
			return braces || (forms != null && forms.join() !== 'one,other') ? [key] : [];
		});
		expect(wrong).toEqual([]);
	});

	it('has no key the code does not name', () => {
		const code = sources(FRONTEND)
			.filter((path) => !relative(FRONTEND, path).startsWith('lib/i18n/'))
			.map((path) => readFileSync(path, 'utf8'))
			.join('\n');
		const unused = Object.keys(en).filter(
			(key) => !code.includes(`'${key}'`) && !code.includes(`"${key}"`),
		);
		expect(unused).toEqual([]);
	});
});
