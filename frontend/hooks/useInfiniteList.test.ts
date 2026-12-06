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

	it('reads a page again when rows are removed while it is in flight', async () => {
		let server = Array.from({ length: 20 }, (_, index) => `q${index}`);
		const deferred: ((value: { items: string[]; total: number }) => void)[] = [];
		const asked: number[] = [];
		const fetchPage = (skip: number, limit: number) => {
			asked.push(skip);
			if (skip === 0)
				return Promise.resolve({ items: server.slice(0, limit), total: server.length });
			return new Promise<{ items: string[]; total: number }>((resolve) =>
				deferred.push(resolve),
			);
		};
		const { result } = renderHook(() => useInfiniteList(fetchPage, { pageSize: 10 }));
		await waitFor(() => expect(result.current.items).toHaveLength(10));
		act(() => result.current.loadMore());
		expect(result.current.isLoadingMore).toBe(true);

		// q3 is rejected while the second page is in flight; the server reads
		// that page after the write, from offset 10, which q10 has left for 9.
		server = server.filter((id) => id !== 'q3');
		act(() => result.current.removeItems((id) => id === 'q3'));
		await act(async () => deferred[0]({ items: server.slice(10, 20), total: server.length }));
		expect(result.current.items).toEqual(server.slice(0, 9));
		expect(result.current.isLoadingMore).toBe(false);

		act(() => result.current.loadMore());
		await act(async () => deferred[1]({ items: server.slice(9, 19), total: server.length }));
		expect(asked).toEqual([0, 10, 9]);
		expect(result.current.items).toEqual(server);
		expect(result.current.hasMore).toBe(false);
	});

	it('reads the first page again when rows are removed while it is in flight', async () => {
		let server = ['q0', 'q1', 'q2'];
		const deferred: ((value: { items: string[]; total: number }) => void)[] = [];
		const fetchPage = () =>
			new Promise<{ items: string[]; total: number }>((resolve) => deferred.push(resolve));
		const { result } = renderHook(() => useInfiniteList(fetchPage, { pageSize: 10 }));
		await waitFor(() => expect(deferred).toHaveLength(1));

		const before = [...server];
		server = ['q0', 'q2'];
		act(() => result.current.removeItems((id) => id === 'q1'));
		expect(deferred).toHaveLength(2);
		await act(async () => deferred[0]({ items: before, total: before.length }));
		expect(result.current.isLoading).toBe(true);
		await act(async () => deferred[1]({ items: server, total: server.length }));
		expect(result.current.items).toEqual(['q0', 'q2']);
	});
});
