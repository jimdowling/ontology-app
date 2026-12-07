// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ChatInput } from './ChatInput';
import { MessageBubble } from './MessageBubble';

afterEach(cleanup);

describe('the chat input', () => {
	it('sends a question, and while it is answered offers Stop in place of Send', () => {
		const onSend = vi.fn(async () => true);
		const onStop = vi.fn();
		const { rerender } = render(
			<ChatInput onSend={onSend} onStop={onStop} isLoading={false} />,
		);

		const send = screen.getByRole('button', { name: 'Send message' }) as HTMLButtonElement;
		expect(send.disabled).toBe(true);
		fireEvent.input(screen.getByRole('textbox', { name: 'Question' }), {
			target: { value: 'How many orders?' },
		});
		expect(send.disabled).toBe(false);
		expect(screen.queryByRole('button', { name: 'Stop generation' })).toBeNull();

		rerender(<ChatInput onSend={onSend} onStop={onStop} isLoading />);

		expect(screen.queryByRole('button', { name: 'Send message' })).toBeNull();
		fireEvent.click(screen.getByRole('button', { name: 'Stop generation' }));
		expect(onStop).toHaveBeenCalledTimes(1);
		expect(onSend).not.toHaveBeenCalled();
	});
});

describe('a stopped question', () => {
	it('says it was stopped and that nothing of it was kept', () => {
		render(
			<MessageBubble
				message={{
					id: 'q1',
					role: 'user',
					content: 'How many orders?',
					stopped: true,
					timestamp: 0,
				}}
			/>,
		);

		expect(
			screen.getByText('Stopped before it was answered: nothing of it was kept.'),
		).toBeTruthy();
	});

	it('says nothing of the kind on a question that was answered', () => {
		render(
			<MessageBubble
				message={{ id: 'q1', role: 'user', content: 'How many orders?', timestamp: 0 }}
			/>,
		);

		expect(screen.queryByText(/Stopped/)).toBeNull();
	});
});
