// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { commandsApi } from '@/api/commands';
import { ProcessesView } from '@/components/explorationPage/ProcessesView';
import { TaxonomyView } from '@/components/explorationPage/TaxonomyView';
import { CommandState, CommandTab } from '@/enums/commands';
import { ReviewState } from '@/enums/documents';
import { item } from '@/test/documents';
import type { CommandHistoryEntry, CommandHistoryPage, CommandPreview } from '@/types/commands';
import { COMMAND_EXAMPLES, CommandPanel, OPEN_KEY } from './CommandPanel';

const entry = (fields: Partial<CommandHistoryEntry> = {}): CommandHistoryEntry => ({
	id: 'e-rename',
	tab: CommandTab.Processes,
	command: 'rename Picker to Order picker and certify all in Picking',
	answer: '2 changes, 3 objects: Apply to make them.',
	operations: [
		{ op: 'rename_role', summary: 'Rename the role Picker to Order picker', count: 1 },
		{ op: 'certify_all', summary: 'Certify 2 statements in Picking', count: 2 },
	],
	count: 3,
	preview: 'preview-1',
	state: CommandState.Proposed,
	generation: null,
	done: [],
	skipped: [],
	reason: null,
	created_at: '2026-12-05T10:00:00+00:00',
	decided_at: null,
	...fields,
});

const page = (...entries: CommandHistoryEntry[]): CommandHistoryPage => ({
	data: entries,
	count: entries.length,
	total: entries.length,
});

const APPLIED = entry({
	state: CommandState.Applied,
	preview: null,
	generation: 7,
	done: ['Rename the role Picker to Order picker'],
	skipped: [
		{
			summary: 'Certify 2 statements in Picking',
			reason: 'Nothing it names could be decided.',
		},
	],
	decided_at: '2026-12-05T10:01:00+00:00',
});

const history = () => vi.spyOn(commandsApi, 'history');

/** An answer as the chat's message shows it, which drops a closing period. */
const shown = (answer: string) => answer.replace(/\.$/, '');

const ask = (command: string) => {
	fireEvent.change(screen.getByRole('textbox', { name: 'Command' }), {
		target: { value: command },
	});
	fireEvent.click(screen.getByRole('button', { name: 'Send command' }));
};

beforeEach(() => {
	localStorage.clear();
});

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('the command panel', () => {
	it('collapses to a handle, and the browser remembers it', async () => {
		history().mockResolvedValue(page());
		const { unmount } = render(<CommandPanel tab={CommandTab.Taxonomy} />);
		expect(await screen.findByRole('complementary', { name: 'Commands' })).toBeTruthy();

		fireEvent.click(screen.getByRole('button', { name: 'Hide commands' }));

		const handle = screen.getByRole('button', { name: 'Show commands' });
		expect(handle.textContent).toBe('Commands');
		expect(screen.queryByRole('complementary', { name: 'Commands' })).toBeNull();
		expect(localStorage.getItem(OPEN_KEY)).toBe('false');
		unmount();

		render(<CommandPanel tab={CommandTab.Processes} />);
		fireEvent.click(screen.getByRole('button', { name: 'Show commands' }));
		expect(await screen.findByRole('complementary', { name: 'Commands' })).toBeTruthy();
		expect(localStorage.getItem(OPEN_KEY)).toBe('true');
	});

	it('shows the thread the server keeps, oldest first, each as it ended', async () => {
		const expired = entry({
			id: 'e-expired',
			command: 'add step 2 to Picking: Check the stock',
			operations: [
				{ op: 'add_step', summary: "Add step 2 to Picking: 'Check the stock'", count: 3 },
			],
			preview: null,
			state: CommandState.Expired,
			reason: 'This preview is not held any more.',
			created_at: '2026-12-05T10:05:00+00:00',
		});
		const refused = entry({
			id: 'e-refused',
			command: 'delete the process Picking',
			answer: 'I cannot do that: deleting a process. Nothing was changed.',
			operations: [],
			count: 0,
			preview: null,
			state: CommandState.Refused,
			created_at: '2026-12-05T10:06:00+00:00',
		});
		const read = history().mockResolvedValue(page(refused, expired, APPLIED));
		render(<CommandPanel tab={CommandTab.Processes} />);

		const thread = await screen.findByRole('list', { name: 'Command messages' });
		expect(read).toHaveBeenCalledWith(CommandTab.Processes, { limit: 50 });
		const text = thread.textContent ?? '';
		expect(text.indexOf(APPLIED.command)).toBeLessThan(text.indexOf(expired.command));
		expect(text.indexOf(expired.command)).toBeLessThan(text.indexOf(refused.command));
		const [applied, gone] = within(thread).getAllByRole('region', { name: 'Preview' });
		expect(within(applied).getByText('Applied in generation 7')).toBeTruthy();
		expect(
			within(thread).getByText('Done: Rename the role Picker to Order picker.'),
		).toBeTruthy();
		expect(
			within(thread).getByText(
				'Skipped Certify 2 statements in Picking: Nothing it names could be decided.',
			),
		).toBeTruthy();
		expect(
			within(gone).getByText('Expired: ask again to see what the command would do now.'),
		).toBeTruthy();
		expect(within(thread).queryByRole('button', { name: 'Apply' })).toBeNull();
		expect(text).toContain(shown(refused.answer));
		expect(screen.queryByRole('list', { name: 'Example commands' })).toBeNull();
	});

	it('shows a command being applied and one whose outcome is unknown, neither to apply', async () => {
		const applying = entry({
			id: 'e-applying',
			command: 'certify all in Picking',
			preview: null,
			state: CommandState.Applying,
			created_at: '2026-12-05T10:05:00+00:00',
		});
		const unknown = entry({
			id: 'e-unknown',
			preview: null,
			state: CommandState.Unknown,
			reason: 'The app stopped before it recorded the outcome: look at the Taxonomy or Processes view before asking again.',
			done: ['Rename the role Picker to Order picker'],
		});
		history().mockResolvedValue(page(applying, unknown));
		render(<CommandPanel tab={CommandTab.Processes} />);

		const thread = await screen.findByRole('list', { name: 'Command messages' });
		const [stopped, writing] = within(thread).getAllByRole('region', { name: 'Preview' });
		expect(
			within(writing).getByText(
				'Being applied: the outcome shows here once the write is accepted or has failed.',
			),
		).toBeTruthy();
		expect(
			within(stopped).getByText(
				'Outcome unknown. The app stopped before it recorded the outcome: look at the Taxonomy or Processes view before asking again.',
			),
		).toBeTruthy();
		expect(within(thread).queryByText(/^Refused/)).toBeNull();
		expect(within(thread).queryByText(/^Done:/)).toBeNull();
		expect(within(thread).queryByRole('button', { name: 'Apply' })).toBeNull();
		expect(within(thread).queryByRole('button', { name: 'Cancel' })).toBeNull();
	});

	it('previews a command, then applies it and shows what was done', async () => {
		const read = history().mockResolvedValueOnce(page());
		const interpret = vi.spyOn(commandsApi, 'interpret').mockResolvedValue({
			answer: entry().answer,
			preview: 'preview-1',
			operations: [],
			count: 3,
			entry: entry(),
		} as CommandPreview);
		const apply = vi.spyOn(commandsApi, 'apply').mockResolvedValue({
			data: { done: APPLIED.done, skipped: APPLIED.skipped },
		});
		const onApplied = vi.fn();
		render(
			<CommandPanel
				tab={CommandTab.Processes}
				processId="p-picking"
				processName="Picking"
				onApplied={onApplied}
			/>,
		);
		expect(await screen.findByText('Applies to Processes, Picking')).toBeTruthy();

		ask(entry().command);

		const preview = await screen.findByRole('region', { name: 'Preview' });
		expect(interpret).toHaveBeenCalledWith(
			CommandTab.Processes,
			entry().command,
			'p-picking',
			expect.any(String),
		);
		expect(within(preview).getByText('Certify 2 statements in Picking')).toBeTruthy();
		expect(within(preview).getByText('3 objects')).toBeTruthy();
		expect(apply).not.toHaveBeenCalled();

		read.mockResolvedValue(page(APPLIED));
		fireEvent.click(within(preview).getByRole('button', { name: 'Apply' }));

		await waitFor(() => expect(onApplied).toHaveBeenCalled());
		expect(apply).toHaveBeenCalledWith(CommandTab.Processes, 'preview-1');
		expect(await screen.findByText('Applied in generation 7')).toBeTruthy();
		expect(screen.getByText('Done: Rename the role Picker to Order picker.')).toBeTruthy();
		expect(screen.queryByRole('button', { name: 'Apply' })).toBeNull();
	});

	it('cancels a preview on the server without applying it', async () => {
		const read = history().mockResolvedValue(page(entry()));
		const cancel = vi
			.spyOn(commandsApi, 'cancel')
			.mockResolvedValue({ data: { cancelled: true } });
		const apply = vi.spyOn(commandsApi, 'apply');
		render(<CommandPanel tab={CommandTab.Processes} />);
		const preview = await screen.findByRole('region', { name: 'Preview' });

		read.mockResolvedValue(page(entry({ state: CommandState.Cancelled, preview: null })));
		fireEvent.click(within(preview).getByRole('button', { name: 'Cancel' }));

		expect(await screen.findByText('Cancelled')).toBeTruthy();
		expect(cancel).toHaveBeenCalledWith(CommandTab.Processes, 'preview-1');
		expect(apply).not.toHaveBeenCalled();
	});

	it('answers a command it cannot do without a preview', async () => {
		history().mockResolvedValue(page());
		const answer = "I found no Term 'Shipment'. Nothing was changed.";
		vi.spyOn(commandsApi, 'interpret').mockResolvedValue({
			answer,
			preview: null,
			operations: [],
			count: 0,
			entry: entry({
				tab: CommandTab.Taxonomy,
				command: 'Backorder is a kind of Shipment',
				answer,
				operations: [],
				count: 0,
				preview: null,
				state: CommandState.Refused,
			}),
		});
		render(<CommandPanel tab={CommandTab.Taxonomy} />);
		await screen.findByRole('list', { name: 'Example commands' });

		ask('Backorder is a kind of Shipment');

		await waitFor(() =>
			expect(screen.getByRole('list', { name: 'Command messages' }).textContent).toContain(
				shown(answer),
			),
		);
		expect(screen.queryByRole('region', { name: 'Preview' })).toBeNull();
		expect(screen.queryByRole('list', { name: 'Example commands' })).toBeNull();
	});

	it('shows a stale preview as the server kept it', async () => {
		const read = history().mockResolvedValue(page(entry()));
		vi.spyOn(commandsApi, 'apply').mockResolvedValue({
			error: true,
			status: 409,
			message: 'Picker changed since the preview, or is gone: ask again',
		} as Awaited<ReturnType<typeof commandsApi.apply>>);
		const onApplied = vi.fn();
		render(<CommandPanel tab={CommandTab.Processes} onApplied={onApplied} />);
		const preview = await screen.findByRole('region', { name: 'Preview' });

		read.mockResolvedValue(
			page(
				entry({
					state: CommandState.Stale,
					preview: null,
					reason: 'Picker changed since the preview, or is gone: ask again',
				}),
			),
		);
		fireEvent.click(within(preview).getByRole('button', { name: 'Apply' }));

		expect(
			await screen.findByText(
				'Not applied: Picker changed since the preview, or is gone: ask again',
			),
		).toBeTruthy();
		expect(onApplied).not.toHaveBeenCalled();
	});

	it('keeps the preview open when a job holds the ontology, and says so', async () => {
		history().mockResolvedValue(page(entry()));
		vi.spyOn(commandsApi, 'apply').mockResolvedValue({
			error: true,
			status: 423,
			message: 'The ontology is being updated by a job; try again in 30 s.',
		} as Awaited<ReturnType<typeof commandsApi.apply>>);
		render(<CommandPanel tab={CommandTab.Processes} />);
		const preview = await screen.findByRole('region', { name: 'Preview' });

		fireEvent.click(within(preview).getByRole('button', { name: 'Apply' }));

		expect((await screen.findByRole('alert')).textContent).toBe(
			'The ontology is being updated by a job; try again in 30 s. The preview is kept: apply it again then.',
		);
		expect(within(preview).getByRole('button', { name: 'Apply' })).toBeTruthy();
	});

	it('shows a command the server did not take, and keeps it out of the thread', async () => {
		history().mockResolvedValue(page());
		vi.spyOn(commandsApi, 'interpret').mockResolvedValue({
			error: true,
			status: 429,
			message: 'Too many requests',
		} as Awaited<ReturnType<typeof commandsApi.interpret>>);
		render(<CommandPanel tab={CommandTab.Taxonomy} />);
		await screen.findByRole('list', { name: 'Example commands' });

		ask('certify all');

		expect((await screen.findByRole('alert')).textContent).toBe('Too many requests');
		expect(screen.getByText('certify all')).toBeTruthy();
	});

	it('sends on Enter, takes a new line on Shift+Enter, and fills an example', async () => {
		history().mockResolvedValue(page());
		const interpret = vi.spyOn(commandsApi, 'interpret').mockResolvedValue({
			answer: 'ok',
			preview: null,
			operations: [],
			count: 0,
			entry: entry({ tab: CommandTab.Taxonomy, operations: [], preview: null }),
		});
		render(<CommandPanel tab={CommandTab.Taxonomy} />);
		const example = COMMAND_EXAMPLES[CommandTab.Taxonomy][0];
		fireEvent.click(await screen.findByRole('button', { name: example }));
		const input = screen.getByRole('textbox', { name: 'Command' }) as HTMLTextAreaElement;
		expect(input.value).toBe(example);

		fireEvent.keyDown(input, { key: 'Enter', shiftKey: true });
		expect(interpret).not.toHaveBeenCalled();
		fireEvent.keyDown(input, { key: 'Enter' });

		await waitFor(() =>
			expect(interpret).toHaveBeenCalledWith(
				CommandTab.Taxonomy,
				example,
				null,
				expect.any(String),
			),
		);
		expect(input.value).toBe('');
	});

	it('clears the thread on the server after a confirmation', async () => {
		history().mockResolvedValue(page(APPLIED));
		const clear = vi.spyOn(commandsApi, 'clear').mockResolvedValue({ data: { deleted: 1 } });
		render(<CommandPanel tab={CommandTab.Processes} />);
		await screen.findByText('Applied in generation 7');

		fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
		expect(clear).not.toHaveBeenCalled();
		fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Clear' }));

		expect(await screen.findByRole('list', { name: 'Example commands' })).toBeTruthy();
		expect(clear).toHaveBeenCalledWith(CommandTab.Processes);
		expect(screen.queryByText(APPLIED.command)).toBeNull();
	});
});

describe('the Terms and Analysis pages', () => {
	it.each([
		[CommandTab.Terms, 'Terms', 'explain Pick wave to me'],
		[CommandTab.Analysis, 'Analysis', 'explain Backorders by city to me'],
	])('offer the %s examples and send one as written', async (tab, name, explain) => {
		const read = history().mockResolvedValue(page());
		const interpret = vi.spyOn(commandsApi, 'interpret').mockResolvedValue({
			answer: 'ok',
			preview: null,
			operations: [],
			count: 0,
			entry: entry({ tab, command: explain, operations: [], preview: null }),
		});
		render(<CommandPanel tab={tab} />);

		const examples = await screen.findByRole('list', { name: 'Example commands' });
		expect(read).toHaveBeenCalledWith(tab, { limit: 50 });
		const offered = within(examples)
			.getAllByRole('button')
			.map((button) => button.textContent);
		expect(offered).toEqual(COMMAND_EXAMPLES[tab]);
		expect(offered.length).toBeGreaterThanOrEqual(4);
		expect(offered.length).toBeLessThanOrEqual(5);
		expect(offered).toContain('certify all');
		expect(offered).toContain(explain);
		expect(screen.getByText(`Applies to ${name}`)).toBeTruthy();
		expect(
			screen.getByText(`Write what to change in the ${name} view`, { exact: false }),
		).toBeTruthy();

		fireEvent.click(within(examples).getByRole('button', { name: explain }));
		fireEvent.click(screen.getByRole('button', { name: 'Send command' }));

		await waitFor(() =>
			expect(interpret).toHaveBeenCalledWith(tab, explain, null, expect.any(String)),
		);
	});

	it('name the page in the confirmation that clears its commands', async () => {
		history().mockResolvedValue(page(entry({ tab: CommandTab.Analysis })));
		render(<CommandPanel tab={CommandTab.Analysis} />);
		await screen.findByRole('region', { name: 'Preview' });

		fireEvent.click(screen.getByRole('button', { name: 'Clear' }));

		expect(screen.getByRole('dialog').textContent).toContain(
			'Your commands in the Analysis view',
		);
	});
});

describe('the full text of an operation', () => {
	const DEFINITION =
		'A box the picker fills at a pick face, one per order line, and carries to the packing bench.';
	const CUT = `Define Tote as '${DEFINITION.slice(0, 57)}...'`;
	const defined = (text: string | null | undefined, summary = CUT) =>
		entry({
			tab: CommandTab.Terms,
			command: 'define Tote',
			operations: [{ op: 'define_term', summary, text, count: 1 }],
			count: 1,
		});

	it('is quoted under a summary that cuts it', async () => {
		history().mockResolvedValue(page(defined(DEFINITION)));
		render(<CommandPanel tab={CommandTab.Terms} />);

		const preview = await screen.findByRole('region', { name: 'Preview' });
		expect(within(preview).getByText(CUT, { exact: false })).toBeTruthy();
		const quote = within(preview).getByRole('blockquote', { name: 'Full text' });
		expect(quote.textContent).toBe(DEFINITION);
		expect(within(preview).queryByRole('button', { name: 'Show all' })).toBeNull();
		expect(within(preview).getByRole('button', { name: 'Apply' })).toBeTruthy();
	});

	it('starts at the first lines of a long text, which Show all opens', async () => {
		const long = `${'The picker scans the tote, then the pick face.\n'.repeat(40)}Then the tote goes to the bench.`;
		expect(long.length).toBeGreaterThan(1900);
		history().mockResolvedValue(page(defined(long)));
		render(<CommandPanel tab={CommandTab.Terms} />);

		const preview = await screen.findByRole('region', { name: 'Preview' });
		const quote = within(preview).getByRole('blockquote', { name: 'Full text' });
		expect(quote.textContent).toBe(long);
		expect(quote.className).toContain('line-clamp-4');
		const toggle = within(preview).getByRole('button', { name: 'Show all' });
		expect(toggle.getAttribute('aria-expanded')).toBe('false');

		fireEvent.click(toggle);

		expect(quote.className).not.toContain('line-clamp-4');
		const less = within(preview).getByRole('button', { name: 'Show less' });
		expect(less.getAttribute('aria-expanded')).toBe('true');
		fireEvent.click(less);
		expect(quote.className).toContain('line-clamp-4');
	});

	it('stays under the summary of a command that was applied', async () => {
		history().mockResolvedValue(
			page({
				...defined(DEFINITION),
				state: CommandState.Applied,
				preview: null,
				generation: 8,
				done: [CUT],
			}),
		);
		render(<CommandPanel tab={CommandTab.Terms} />);

		const preview = await screen.findByRole('region', { name: 'Preview' });
		expect(within(preview).getByRole('blockquote', { name: 'Full text' }).textContent).toBe(
			DEFINITION,
		);
		expect(within(preview).getByText('Applied in generation 8')).toBeTruthy();
	});

	it.each([
		['the summary holds all of it', 'Tote', 'Rename the Term Bin to Tote'],
		['the operation writes no text', null, 'Certify Backorder'],
		['the server sends none', undefined, 'Certify Backorder'],
		['it is blank', '  \n', 'Certify Backorder'],
	])('is left out when %s', async (_why, text, summary) => {
		history().mockResolvedValue(page(defined(text, summary)));
		render(<CommandPanel tab={CommandTab.Terms} />);

		const preview = await screen.findByRole('region', { name: 'Preview' });
		expect(within(preview).getByText(summary)).toBeTruthy();
		expect(within(preview).queryByRole('blockquote')).toBeNull();
		expect(within(preview).queryByRole('button', { name: 'Show all' })).toBeNull();
	});
});

describe('a command being read', () => {
	const STOPPED_REASON = 'Stopped while it was being read: nothing was changed.';

	it('turns Send into Stop, which stops it on the server and shows it stopped', async () => {
		let answer: (value: Awaited<ReturnType<typeof commandsApi.interpret>>) => void = () => {};
		const read = history().mockResolvedValue(page());
		const interpret = vi.spyOn(commandsApi, 'interpret').mockImplementation(
			() =>
				new Promise((resolve) => {
					answer = resolve;
				}),
		);
		const stop = vi.spyOn(commandsApi, 'stop').mockResolvedValue({ data: { stopped: true } });
		render(<CommandPanel tab={CommandTab.Taxonomy} />);
		await waitFor(() => expect(read).toHaveBeenCalled());

		ask('certify all');

		const stopButton = await screen.findByRole('button', { name: 'Stop command' });
		expect(screen.queryByRole('button', { name: 'Send command' })).toBeNull();
		const requestId = interpret.mock.calls[0][3];
		read.mockResolvedValue(
			page(
				entry({
					id: 'e-stopped',
					tab: CommandTab.Taxonomy,
					command: 'certify all',
					answer: '',
					operations: [],
					count: 0,
					preview: null,
					state: CommandState.Cancelled,
					reason: STOPPED_REASON,
				}),
			),
		);
		fireEvent.click(stopButton);

		expect(await screen.findByText(STOPPED_REASON)).toBeTruthy();
		expect(stop).toHaveBeenCalledWith(CommandTab.Taxonomy, requestId);
		expect(screen.getByRole('button', { name: 'Send command' })).toBeTruthy();
		answer({ message: STOPPED_REASON, error: true, status: 409 } as never);
		await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
	});

	it('keeps the answer of a command whose answer came before the stop', async () => {
		let answer: (value: Awaited<ReturnType<typeof commandsApi.interpret>>) => void = () => {};
		history().mockResolvedValue(page());
		vi.spyOn(commandsApi, 'interpret').mockImplementation(
			() =>
				new Promise((resolve) => {
					answer = resolve;
				}),
		);
		vi.spyOn(commandsApi, 'stop').mockResolvedValue({ data: { stopped: false } });
		render(<CommandPanel tab={CommandTab.Processes} />);

		ask(entry().command);
		fireEvent.click(await screen.findByRole('button', { name: 'Stop command' }));
		answer({
			answer: entry().answer,
			preview: 'preview-1',
			operations: [],
			count: 3,
			entry: entry(),
		} as never);

		expect(await screen.findByRole('button', { name: 'Apply' })).toBeTruthy();
	});
});

describe('the views', () => {
	const picking = {
		id: 'p-picking',
		name: 'Picking',
		state: ReviewState.Extracted,
		documents: ['doc-handbook'],
		item: item({ kind: 'Process', id: 'p-picking', name: 'Picking', text: null }),
		steps: [],
	};

	beforeEach(() => {
		history().mockResolvedValue(page());
	});

	it('give the commands to a member who may decide, and only to one', async () => {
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
		expect(screen.queryByRole('complementary', { name: 'Commands' })).toBeNull();
		expect(screen.queryByRole('button', { name: 'Show commands' })).toBeNull();

		rerender(view(true));
		expect(await screen.findByRole('complementary', { name: 'Commands' })).toBeTruthy();
		cleanup();

		render(
			<TaxonomyView
				graph={{ nodes: [], links: [] }}
				resolve={(found) => found}
				canDecide
				onDecided={vi.fn()}
				onOpenTerm={vi.fn()}
			/>,
		);
		expect(await screen.findByText('Applies to Taxonomy')).toBeTruthy();
	});

	it('give the commands in the Processes view before any process', async () => {
		render(
			<ProcessesView
				processes={[]}
				rules={[]}
				graph={null}
				resolve={(found) => found}
				canDecide
				onDecided={vi.fn()}
			/>,
		);

		expect(await screen.findByText('Applies to Processes')).toBeTruthy();
	});
});
