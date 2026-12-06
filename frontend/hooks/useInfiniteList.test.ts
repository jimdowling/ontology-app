// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { useInfiniteList } from './useInfiniteList';

describe('useInfiniteList', () => {
	it('reads on from the right row after rows the server dropped are removed', async () => {
		let server = Array.from({ length: 25 }, (_, index) => `q${index}`);
		const fetchPage = async (skip: number, limit: number) => ({
			items: server.slice(skip, skip + limit),
			total: server.length,
		});
		const { result } = renderHook(() => useInfiniteList(fetchPage, { pageSize: 10 }));
		await waitFor(() => expect(result.current.items).toHaveLength(10));

		server = server.filter((id) => id !== 'q1' && id !== 'q4');
		act(() => result.current.removeItems((id) => id === 'q1' || id === 'q4'));
		expect(result.current.total).toBe(23);
		act(() => result.current.loadMore());

		await waitFor(() => expect(result.current.items).toHaveLength(18));
		expect(result.current.items).toEqual(server.slice(0, 18));
		expect(result.current.hasMore).toBe(true);
	});
});
