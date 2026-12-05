// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';

import { plural } from './plural';

describe('plural', () => {
	it('agrees the noun with its count', () => {
		expect(plural(1, 'file')).toBe('1 file');
		expect(plural(0, 'file')).toBe('0 files');
		expect(plural(2, 'indexed file')).toBe('2 indexed files');
		expect(plural(12_000, 'passage')).toBe('12,000 passages');
		expect(plural(3, 'entry', 'entries')).toBe('3 entries');
	});
});
