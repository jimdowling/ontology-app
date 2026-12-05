// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { commandsApi } from '@/api/commands';
import { CommandTab } from '@/enums/commands';
import { ReviewState } from '@/enums/documents';
import { item } from '@/test/documents';
import type { CommandPreview, PlannedOperation } from '@/types/commands';
import { COMMAND_EXAMPLES, CommandPanel } from './CommandPanel';
import { ProcessesView } from './ProcessesView';

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
	sessionStorage.clear();
});

const operation = (summary: string, count = 1): PlannedOperation => ({
	op: 'certify',
	summary,
	relation: null,
	targets: [],
	process: null,
	position: null,
	text: null,
	count,
});

const PREVIEW: CommandPreview = {
	answer: '2 changes, 3 objects: Apply to make them.',
	preview: 'preview-1',
	operations: [
		operation('Rename the role Picker to Order picker'),
		operation('Certify 2 statements in Picking', 2),
	],
	count: 3,
};

const ask = (command: string) => {
	fireEvent.change(screen.getByRole('textbox', { name: 'Command' }), {
		target: { value: command },
	});
	fireEvent.click(screen.getByRole('button', { name: 'Send' }));
};

describe('the command panel', () => {
	it('previews a command, then applies it and says what was done', async () => {
		const interpret = vi.spyOn(commandsApi, 'interpret').mockResolvedValue(PREVIEW);
		const apply = vi.spyOn(commandsApi, 'apply').mockResolvedValue({
			data: {
				done: ['Rename the role Picker to Order picker'],
				skipped: [
					{
						summary: 'Certify 2 statements in Picking',
						reason: 'Nothing it names could be decided.',
					},
				],
			},
		});
		const onApplied = vi.fn();
		render(
			<CommandPanel tab={CommandTab.Processes} processId="p-picking" onApplied={onApplied} />,
		);

		ask('rename Picker to Order picker and certify all in Picking');

		const preview = await screen.findByLabelText('Preview');
		expect(interpret).toHaveBeenCalledWith(
			CommandTab.Processes,
			'rename Picker to Order picker and certify all in Picking',
			'p-picking',
		);
		expect(screen.getByText(PREVIEW.answer)).toBeTruthy();
		expect(within(preview).getByText('Certify 2 statements in Picking')).toBeTruthy();
		expect(within(preview).getByText('3 objects')).toBeTruthy();
		expect(apply).not.toHaveBeenCalled();

		fireEvent.click(within(preview).getByRole('button', { name: 'Apply' }));

		await waitFor(() => expect(onApplied).toHaveBeenCalled());
		expect(apply).toHaveBeenCalledWith(CommandTab.Processes, 'preview-1');
		expect(screen.getByText('Done: Rename the role Picker to Order picker.')).toBeTruthy();
		expect(
			screen.getByText(
				'Skipped Certify 2 statements in Picking: Nothing it names could be decided.',
			),
		).toBeTruthy();
		expect(within(preview).getByText('Applied')).toBeTruthy();
		expect(within(preview).queryByRole('button', { name: 'Apply' })).toBeNull();
	});

	it('drops a preview on Cancel without writing', async () => {
		vi.spyOn(commandsApi, 'interpret').mockResolvedValue(PREVIEW);
		const apply = vi.spyOn(commandsApi, 'apply');
		render(<CommandPanel tab={CommandTab.Processes} />);

		ask('certify all');
		const preview = await screen.findByLabelText('Preview');
		fireEvent.click(within(preview).getByRole('button', { name: 'Cancel' }));

		expect(within(preview).getByText('Cancelled')).toBeTruthy();
		expect(apply).not.toHaveBeenCalled();
	});

	it('answers a command it cannot do without a preview', async () => {
		vi.spyOn(commandsApi, 'interpret').mockResolvedValue({
			answer: "I found no Term 'Shipment'. Nothing was changed.",
			preview: null,
			operations: [],
			count: 0,
		});
		render(<CommandPanel tab={CommandTab.Taxonomy} />);

		ask('Backorder is a kind of Shipment');

		expect(
			await screen.findByText("I found no Term 'Shipment'. Nothing was changed."),
		).toBeTruthy();
		expect(screen.queryByLabelText('Preview')).toBeNull();
	});

	it('shows an apply the server refuses as an error and keeps the view as it was', async () => {
		vi.spyOn(commandsApi, 'interpret').mockResolvedValue(PREVIEW);
		vi.spyOn(commandsApi, 'apply').mockResolvedValue({
			error: true,
			status: 409,
			message: 'step 1 of Picking changed since the preview, or is gone: ask again',
		} as Awaited<ReturnType<typeof commandsApi.apply>>);
		const onApplied = vi.fn();
		render(<CommandPanel tab={CommandTab.Processes} onApplied={onApplied} />);

		ask('certify all');
		fireEvent.click(
			within(await screen.findByLabelText('Preview')).getByRole('button', { name: 'Apply' }),
		);

		expect((await screen.findByRole('alert')).textContent).toContain(
			'changed since the preview',
		);
		expect(onApplied).not.toHaveBeenCalled();
	});

	it('says to ask again when the server no longer holds the preview', async () => {
		vi.spyOn(commandsApi, 'interpret').mockResolvedValue(PREVIEW);
		const apply = vi.spyOn(commandsApi, 'apply').mockResolvedValue({
			error: true,
			status: 409,
			message:
				'This preview is not held any more: a preview is kept for 15 minutes. Nothing was changed: ask again to see what the command would do now.',
		} as Awaited<ReturnType<typeof commandsApi.apply>>);
		render(<CommandPanel tab={CommandTab.Taxonomy} />);

		ask('certify all');
		const preview = await screen.findByLabelText('Preview');
		fireEvent.click(within(preview).getByRole('button', { name: 'Apply' }));

		expect((await screen.findByRole('alert')).textContent).toContain('ask again');
		expect(apply).toHaveBeenCalledWith(CommandTab.Taxonomy, 'preview-1');
		expect(within(preview).getByText('Cancelled')).toBeTruthy();
	});

	it('fills an example and keeps the conversation for the browser session', async () => {
		vi.spyOn(commandsApi, 'interpret').mockResolvedValue(PREVIEW);
		const { unmount } = render(<CommandPanel tab={CommandTab.Taxonomy} />);

		fireEvent.click(
			screen.getByRole('button', { name: COMMAND_EXAMPLES[CommandTab.Taxonomy][0] }),
		);
		expect((screen.getByRole('textbox', { name: 'Command' }) as HTMLInputElement).value).toBe(
			COMMAND_EXAMPLES[CommandTab.Taxonomy][0],
		);
		fireEvent.click(screen.getByRole('button', { name: 'Send' }));
		await screen.findByLabelText('Preview');
		unmount();

		render(<CommandPanel tab={CommandTab.Taxonomy} />);
		const kept = screen.getByRole('list', { name: 'Command messages' });
		expect(within(kept).getByText(COMMAND_EXAMPLES[CommandTab.Taxonomy][0])).toBeTruthy();
		expect(screen.getByLabelText('Preview')).toBeTruthy();
	});
});

describe('the Processes view', () => {
	const picking = {
		id: 'p-picking',
		name: 'Picking',
		state: ReviewState.Extracted,
		documents: ['doc-handbook'],
		item: item({ kind: 'Process', id: 'p-picking', name: 'Picking', text: null }),
		steps: [],
	};

	it('docks the commands for a member who may decide, and only for one', () => {
		const view = (canDecide: boolean) => (
			<ProcessesView
				processes={[picking]}
				rules={[]}
				graph={null}
				resolve={(found) => found}
				canDecide={canDecide}
				onDecided={vi.fn()}
			/>
		);
		const { rerender } = render(view(false));
		expect(screen.queryByRole('region', { name: 'Commands' })).toBeNull();
		rerender(view(true));
		expect(screen.getByRole('region', { name: 'Commands' })).toBeTruthy();
	});
});
