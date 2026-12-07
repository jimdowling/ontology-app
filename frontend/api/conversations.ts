// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type { AnswerSources } from '@/types/answerSources';
import type { Conversation, ChatMessage } from '@/types/chat';
import type { SemanticQuery } from '@/types/semanticQuery';

export type ConversationSummary = {
	id: string;
	title: string;
	created_at: string;
	updated_at: string;
};

export type ConversationDetail = ConversationSummary & {
	messages: Array<{
		id: string;
		conversation_id: string;
		/** `stopped` marks the question `stops` names as stopped by its asker. */
		role: 'user' | 'assistant' | 'stopped';
		content: string;
		sql_code: string | null;
		sql_response: string | null;
		created_at: string;
		/** Set on an answer; absent from a backend that does not store it. */
		sources?: AnswerSources | null;
		/** What an answer asked of the semantic layer; absent from older answers. */
		semantic_query?: SemanticQuery | null;
		/**
		 * On a `stopped` message, the id of the question it stops, which another
		 * question may follow before it. Absent from older marks, which follow
		 * their question at once.
		 */
		stops?: string | null;
	}>;
};

async function json<T>(input: RequestInfo, init?: RequestInit): Promise<T> {
	const res = await fetch(input, init);
	if (!res.ok) throw new Error(`API ${res.status}: ${res.statusText}`);
	return res.json() as Promise<T>;
}

export const conversationsApi = {
	list: () => json<ConversationSummary[]>('api/conversations'),

	create: (title: string) =>
		json<ConversationSummary>('api/conversations', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ title }),
		}),

	get: (id: string) => json<ConversationDetail>(`api/conversations/${id}`),

	rename: (id: string, title: string) =>
		json<ConversationSummary>(`api/conversations/${id}`, {
			method: 'PATCH',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ title }),
		}),

	delete: (id: string) => fetch(`api/conversations/${id}`, { method: 'DELETE' }),

	addMessage: (
		conversationId: string,
		msg: {
			role: string;
			content: string;
			sqlCode?: string | null;
			sqlResponse?: string | null;
		},
	) =>
		json<{ id: string }>(`api/conversations/${conversationId}/messages`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			// Callers pass the camelCase shape the chat UI works in; the API
			// speaks snake_case, so the rename happens here rather than at
			// every call site.
			body: JSON.stringify({
				role: msg.role,
				content: msg.content,
				sql_code: msg.sqlCode ?? null,
				sql_response: msg.sqlResponse ?? null,
			}),
		}),
};

/** The conversation as the chat shows it: a `stopped` message marks the question it stops. */
export function toConversation(detail: ConversationDetail): Conversation {
	const stopped = new Set(
		detail.messages.flatMap((msg) => (msg.role === 'stopped' && msg.stops ? [msg.stops] : [])),
	);
	const messages: ChatMessage[] = [];
	for (const msg of detail.messages) {
		const asked = messages.at(-1);
		if (msg.role !== 'stopped')
			messages.push(
				stopped.has(msg.id) ? { ...toMessage(msg), stopped: true } : toMessage(msg),
			);
		else if (!msg.stops && asked?.role === 'user')
			messages[messages.length - 1] = { ...asked, stopped: true };
	}
	return {
		id: detail.id,
		title: detail.title,
		createdAt: new Date(detail.created_at).getTime(),
		messages,
	};
}

/** A question or an answer as the chat shows it; `toConversation` folds a `stopped` message. */
export function toMessage(msg: ConversationDetail['messages'][number]): ChatMessage {
	return {
		id: msg.id,
		persistedId: msg.id,
		role: msg.role === 'user' ? 'user' : 'assistant',
		content: msg.content,
		sql: msg.sql_code ?? undefined,
		sqlResponse: msg.sql_response ?? undefined,
		sources: msg.sources ?? undefined,
		semanticQuery: msg.semantic_query ?? undefined,
		draft: msg.semantic_query?.draft ?? undefined,
		timestamp: new Date(msg.created_at).getTime(),
	};
}
