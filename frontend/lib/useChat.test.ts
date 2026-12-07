// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { cancelChat, streamChat, watchChat, type StreamChatCallbacks } from '@/api/chat';
import { toConversation, type ConversationDetail } from '@/api/conversations';
import { useChat } from './useChat';

vi.mock('@/api/chat', () => ({
	streamChat: vi.fn(),
	watchChat: vi.fn(),
	cancelChat: vi.fn(),
}));

const CONVERSATION = 'c-orders';
const QUESTION = 'How many orders did the wwi desk take?';

let sent: StreamChatCallbacks;

beforeEach(() => {
	vi.mocked(streamChat).mockImplementation((_payload, callbacks) => {
		sent = callbacks;
		return new AbortController();
	});
	vi.mocked(watchChat).mockImplementation(() => new AbortController());
});

afterEach(() => {
	vi.clearAllMocks();
	vi.restoreAllMocks();
});

const asking = async () => {
	const chat = renderHook(() => useChat());
	await act(async () => {
		void chat.result.current.sendMessage(QUESTION, CONVERSATION);
	});
	await waitFor(() => expect(streamChat).toHaveBeenCalled());
	act(() => {
		sent.onStart?.();
		sent.onStep({ type: 'step', node: 'semantic_query', label: 'Planning the query' });
	});
	return chat;
};

describe('Stop', () => {
	it('stops the question on the server and shows it stopped', async () => {
		vi.mocked(cancelChat).mockResolvedValue(true);
		const chat = await asking();
		expect(chat.result.current.isLoading).toBe(true);

		await act(async () => chat.result.current.stopGeneration());

		expect(cancelChat).toHaveBeenCalledWith(CONVERSATION);
		expect(chat.result.current.isLoading).toBe(false);
		expect(chat.result.current.messages).toMatchObject([
			{ role: 'user', content: QUESTION, stopped: true },
		]);
		expect(watchChat).not.toHaveBeenCalled();
	});

	it('takes the mark back and picks up the answer when the stop came after it', async () => {
		vi.mocked(cancelChat).mockResolvedValue(false);
		const chat = await asking();

		await act(async () => chat.result.current.stopGeneration());

		await waitFor(() =>
			expect(watchChat).toHaveBeenCalledWith(CONVERSATION, expect.anything()),
		);
		expect(chat.result.current.messages[0].stopped).toBeUndefined();
	});

	it('leaves the run alone when the member only moves to another conversation', async () => {
		const chat = await asking();

		await act(async () => chat.result.current.clearConversation());

		expect(cancelChat).not.toHaveBeenCalled();
	});

	it('shows a question stopped from another tab as stopped', async () => {
		const chat = await asking();

		act(() => sent.onStopped?.());

		expect(chat.result.current.isLoading).toBe(false);
		expect(chat.result.current.messages).toMatchObject([{ role: 'user', stopped: true }]);
	});
});

describe('a conversation reloaded', () => {
	it('shows a stopped question as stopped, with no answer of its own', () => {
		const message = (id: string, role: 'user' | 'assistant' | 'stopped', content = '') => ({
			id,
			conversation_id: CONVERSATION,
			role,
			content,
			sql_code: null,
			sql_response: null,
			created_at: '2026-12-06T10:00:00Z',
		});
		const detail: ConversationDetail = {
			id: CONVERSATION,
			title: 'Orders',
			created_at: '2026-12-06T10:00:00Z',
			updated_at: '2026-12-06T10:00:00Z',
			messages: [
				message('q1', 'user', QUESTION),
				message('s1', 'stopped'),
				message('q2', 'user', QUESTION),
				message('a2', 'assistant', 'The desk took 12 orders.'),
			],
		};

		expect(
			toConversation(detail).messages.map(({ id, role, stopped }) => [id, role, stopped]),
		).toEqual([
			['q1', 'user', true],
			['q2', 'user', undefined],
			['a2', 'assistant', undefined],
		]);
	});

	it('marks the question a stop names when another tab asked before the mark was kept', () => {
		const message = (id: string, role: 'user' | 'assistant' | 'stopped', content = '') => ({
			id,
			conversation_id: CONVERSATION,
			role,
			content,
			sql_code: null,
			sql_response: null,
			created_at: '2026-12-06T10:00:00Z',
		});
		const detail: ConversationDetail = {
			id: CONVERSATION,
			title: 'Orders',
			created_at: '2026-12-06T10:00:00Z',
			updated_at: '2026-12-06T10:00:00Z',
			messages: [
				message('q1', 'user', QUESTION),
				message('q2', 'user', 'Which orders shipped?'),
				{ ...message('s1', 'stopped'), stops: 'q1' },
				message('a2', 'assistant', 'Twelve orders shipped.'),
			],
		};

		expect(
			toConversation(detail).messages.map(({ id, role, stopped }) => [id, role, stopped]),
		).toEqual([
			['q1', 'user', true],
			['q2', 'user', undefined],
			['a2', 'assistant', undefined],
		]);
	});
});
