// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import {
	useCallback,
	useEffect,
	useId,
	useRef,
	useState,
	type FormEvent,
	type KeyboardEvent,
} from 'react';

import { commandsApi } from '@/api/commands';
import { LOCKED } from '@/api/requests';
import { Button } from '@/common/Button';
import { Icon, IconName } from '@/common/icons';
import { ConfirmModal } from '@/common/modal/ConfirmModal';
import { AnswerCard } from '@/components/chatPage/AnswerCard';
import { MessageBubble } from '@/components/chatPage/MessageBubble';
import { ThinkingMessage } from '@/components/chatPage/ThinkingMessage';
import { ButtonTheme, Size } from '@/enums/button';
import { CommandState, CommandTab } from '@/enums/commands';
import { useRememberedFlag } from '@/hooks/useRememberedFlag';
import { t, type TextKey } from '@/lib/i18n';
import type { CommandHistoryEntry } from '@/types/commands';

/** Commands over the wwi order desk's handbook that show what each view takes, the last a question. */
export const COMMAND_EXAMPLES: Record<CommandTab, string[]> = {
	[CommandTab.Taxonomy]: [
		// eslint-disable-next-line i18n/no-literal-ui-text -- a command sent as written, over the example's English term names
		'Backorder is a kind of Order line',
		// eslint-disable-next-line i18n/no-literal-ui-text -- a command sent as written, over the example's English term names
		'Pick wave is part of Order',
		'add the Term Tote: a box the picker fills',
		'certify all',
		'which Terms have no definition?',
	],
	[CommandTab.Processes]: [
		'rename the role Picker to Order picker',
		'add step 2 to Picking: Check the stock',
		'the Packer performs step 2 of Picking',
		'step 2 of Picking uses the Scanner',
		'remove the process Picking',
		'certify all in Picking',
		'how many processes are missing a role?',
	],
	[CommandTab.Terms]: [
		'certify Backorder',
		'define Tote as a box the picker fills',
		'certify all',
		'explain Pick wave to me',
		'which Terms have no definition?',
	],
	[CommandTab.Analysis]: [
		'certify Backorders by city',
		'reject Pick waves by week',
		'certify all',
		'explain Backorders by city to me',
		'how many questions are waiting?',
	],
};

const TAB_NAME: Record<CommandTab, TextKey> = {
	[CommandTab.Taxonomy]: 'exploration.views.taxonomy',
	[CommandTab.Processes]: 'exploration.views.processes',
	[CommandTab.Terms]: 'common.nav.terms',
	[CommandTab.Analysis]: 'common.nav.analysis',
};

export const OPEN_KEY = 'ontology.commands.open';
/** Entries read at a time; the server keeps a member's newest 200 per view. */
const PAGE = 50;

/**
 * The newest page as the server has it, then the older entries read before
 * it: an Apply or a Cancel reads the newest page again without losing the
 * earlier ones the member opened.
 */
const merged = (fresh: CommandHistoryEntry[], held: CommandHistoryEntry[]) => {
	const oldest = fresh.at(-1)?.created_at;
	if (oldest == null) return fresh;
	const ids = new Set(fresh.map((entry) => entry.id));
	return [...fresh, ...held.filter((entry) => !ids.has(entry.id) && entry.created_at < oldest)];
};

const stateLine = (entry: CommandHistoryEntry): string => {
	switch (entry.state) {
		case CommandState.Applied:
			return entry.generation == null
				? t('exploration.commands.applied')
				: t('exploration.commands.appliedIn', { generation: String(entry.generation) });
		case CommandState.Applying:
			return t('exploration.commands.applying');
		case CommandState.Unknown:
			return t('exploration.commands.unknown', {
				reason: entry.reason ?? t('exploration.commands.unknownReason'),
			});
		case CommandState.Cancelled:
			return t('exploration.commands.cancelled');
		case CommandState.Expired:
			return t('exploration.commands.expired');
		case CommandState.Stale:
			return t('exploration.commands.stale', {
				reason: entry.reason ?? t('exploration.commands.staleReason'),
			});
		default:
			return t('exploration.commands.refused', {
				reason: entry.reason ?? t('exploration.commands.refusedReason'),
			});
	}
};

// A text within both is shown whole: about four lines of the panel at its width.
// The line-clamp-4 class repeats WHOLE_TEXT_LINES: Tailwind reads only whole
// class names in the source.
const WHOLE_TEXT_CHARS = 240;
const WHOLE_TEXT_LINES = 4;

/**
 * The whole name or text an operation writes, quoted under its summary with
 * its line breaks. A long one starts at its first lines.
 */
const OperationText = ({ text }: { text: string }) => {
	const [whole, setWhole] = useState(false);
	const quoteId = useId();
	const long = text.length > WHOLE_TEXT_CHARS || text.split('\n').length > WHOLE_TEXT_LINES;
	return (
		<div className="mt-1 flex flex-col items-start gap-1">
			<blockquote
				id={quoteId}
				aria-label={t('exploration.commands.fullText')}
				className={`w-full border-l-2 border-border pl-2 whitespace-pre-wrap text-muted-foreground wrap-anywhere ${
					long && !whole ? 'line-clamp-4' : ''
				}`}
			>
				{text}
			</blockquote>
			{long && (
				<button
					type="button"
					aria-expanded={whole}
					aria-controls={quoteId}
					onClick={() => setWhole((shown) => !shown)}
					className="rounded-sm font-medium text-primary-strong underline outline-none hover:no-underline focus-visible:ring-3 focus-visible:ring-ring/50"
				>
					{whole ? t('exploration.commands.showLess') : t('exploration.commands.showAll')}
				</button>
			)}
		</div>
	);
};

type EntryProps = {
	entry: CommandHistoryEntry;
	busy: boolean;
	/** What an Apply that left the entry proposed was told: a job's lease, a failure. */
	note?: string;
	onApply: (entry: CommandHistoryEntry) => void;
	onCancel: (entry: CommandHistoryEntry) => void;
};

/** A command its member stopped while it was read: kept cancelled, with no answer. */
const stoppedWhileRead = (entry: CommandHistoryEntry) =>
	entry.state === CommandState.Cancelled && entry.operations.length === 0 && entry.answer === '';

const CommandEntry = ({ entry, busy, note, onApply, onCancel }: EntryProps) => {
	const at = Date.parse(entry.created_at);
	if (stoppedWhileRead(entry))
		return (
			<li className="flex flex-col gap-1">
				<MessageBubble
					message={{
						id: `${entry.id}-command`,
						role: 'user',
						content: entry.command,
						timestamp: at,
					}}
				/>
				<p className="text-xs text-muted-foreground">
					{entry.reason ?? t('exploration.commands.stopped')}
				</p>
			</li>
		);
	const proposed = entry.state === CommandState.Proposed && entry.preview != null;
	const preview =
		entry.operations.length > 0 ? (
			<AnswerCard
				label={t('exploration.commands.preview')}
				icon={IconName.Check}
				meta={
					<span className="shrink-0 text-muted-foreground">
						{t('exploration.commands.objects', { count: entry.count })}
					</span>
				}
				tone={
					proposed ||
					entry.state === CommandState.Applied ||
					entry.state === CommandState.Applying
						? 'default'
						: 'notice'
				}
			>
				<ul className="list-disc space-y-0.5 pl-4 text-foreground">
					{entry.operations.map((operation, index) => {
						const text = operation.text?.trim() ?? '';
						return (
							<li key={index}>
								{operation.summary}
								{text !== '' && !operation.summary.includes(text) && (
									<OperationText text={text} />
								)}
							</li>
						);
					})}
				</ul>
				{proposed ? (
					<div className="flex items-center gap-2">
						<Button
							theme={ButtonTheme.Primary}
							size={Size.SMALL}
							type="button"
							loading={busy}
							onClick={() => onApply(entry)}
						>
							{t('common.actions.apply')}
						</Button>
						<Button
							theme={ButtonTheme.Secondary}
							size={Size.SMALL}
							type="button"
							disabled={busy}
							onClick={() => onCancel(entry)}
						>
							{t('common.actions.cancel')}
						</Button>
					</div>
				) : (
					<p className="text-muted-foreground">{stateLine(entry)}</p>
				)}
			</AnswerCard>
		) : null;
	return (
		<li className="flex flex-col gap-3">
			<MessageBubble
				message={{
					id: `${entry.id}-command`,
					role: 'user',
					content: entry.command,
					timestamp: at,
				}}
			/>
			<MessageBubble
				message={{
					id: `${entry.id}-answer`,
					role: 'assistant',
					content: entry.answer,
					timestamp: at,
				}}
				footer={
					<>
						{preview}
						{entry.state === CommandState.Applied && (
							<div className="text-sm text-foreground">
								<p>
									{entry.done.length > 0
										? t('exploration.commands.done', {
												done: entry.done.join('; '),
											})
										: t('exploration.commands.nothingChanged')}
								</p>
								{entry.skipped.map((skipped, index) => (
									<p key={index} className="text-muted-foreground">
										{t('exploration.commands.skipped', {
											summary: skipped.summary,
											reason: skipped.reason,
										})}
									</p>
								))}
							</div>
						)}
						{proposed && note != null && (
							<p role="alert" className="text-sm text-destructive-foreground">
								{note}
							</p>
						)}
					</>
				}
			/>
		</li>
	);
};

type CommandPanelProps = {
	tab: CommandTab;
	/** The process open in the Processes view, which a command names by default. */
	processId?: string | null;
	processName?: string | null;
	/** After a command changed the ontology, so the view is read again. */
	onApplied?: () => void;
};

/**
 * The chat on the right of the Taxonomy and Processes views and of the Terms
 * and Analysis pages, in which a member changes what `tab` shows with text
 * commands, each previewed before it is applied, or asks about what it
 * holds, and the member's history of `tab` as the server keeps it.
 * Collapses to a handle; open or closed is remembered by the browser, for
 * all four at once. Fills the height of its parent.
 */
export const CommandPanel = ({
	tab,
	processId = null,
	processName = null,
	onApplied,
}: CommandPanelProps) => {
	const [open, toggle] = useRememberedFlag(OPEN_KEY, () => true);
	const [entries, setEntries] = useState<CommandHistoryEntry[]>([]);
	const [total, setTotal] = useState(0);
	const [loading, setLoading] = useState(true);
	const [loadError, setLoadError] = useState<string | null>(null);
	const [draft, setDraft] = useState('');
	const [pending, setPending] = useState<{ command: string; at: number } | null>(null);
	// The command being read, under the id a Stop names it by.
	const readingRef = useRef<{ id: string; stopped: boolean } | null>(null);
	const [stopping, setStopping] = useState(false);
	const [failed, setFailed] = useState<{ command: string; message: string; at: number } | null>(
		null,
	);
	const [busy, setBusy] = useState<string | null>(null);
	const [notes, setNotes] = useState<Record<string, string>>({});
	const [clearing, setClearing] = useState(false);
	const [clearBusy, setClearBusy] = useState(false);
	const [clearError, setClearError] = useState<string | null>(null);
	const listRef = useRef<HTMLOListElement>(null);
	const inputRef = useRef<HTMLTextAreaElement>(null);

	const show = useCallback(
		(res: Awaited<ReturnType<typeof commandsApi.history>>) => {
			setLoading(false);
			if (res.error) {
				setLoadError(res.message ?? t('exploration.commands.loadFailed'));
				return;
			}
			setLoadError(null);
			setEntries((held) =>
				merged(
					res.data,
					held.filter((entry) => entry.tab === tab),
				),
			);
			setTotal(res.total);
		},
		[tab],
	);

	const load = async () => show(await commandsApi.history(tab, { limit: PAGE }));

	useEffect(() => {
		let gone = false;
		void commandsApi.history(tab, { limit: PAGE }).then((res) => {
			if (!gone) show(res);
		});
		return () => {
			gone = true;
		};
	}, [tab, show]);

	useEffect(() => {
		listRef.current?.scrollTo?.({ top: listRef.current.scrollHeight });
	}, [entries.length, pending, failed]);

	const loadEarlier = async () => {
		const res = await commandsApi.history(tab, { skip: entries.length, limit: PAGE });
		if (res.error) return;
		setEntries((held) => {
			const ids = new Set(held.map((entry) => entry.id));
			return [...held, ...res.data.filter((entry) => !ids.has(entry.id))];
		});
		setTotal(res.total);
	};

	const send = async (event?: FormEvent) => {
		event?.preventDefault();
		const text = draft.trim();
		if (text === '' || pending != null) return;
		const at = Date.now();
		setDraft('');
		setFailed(null);
		setPending({ command: text, at });
		const reading = { id: crypto.randomUUID(), stopped: false };
		readingRef.current = reading;
		const res = await commandsApi.interpret(tab, text, processId, reading.id);
		if (readingRef.current === reading) readingRef.current = null;
		// A Stop that counted showed the command stopped already.
		if (reading.stopped) return;
		setPending(null);
		if (res.error) {
			setFailed({
				command: text,
				message: res.message ?? t('exploration.commands.failed'),
				at,
			});
			return;
		}
		setEntries((held) => [res.entry, ...held]);
		setTotal((count) => count + 1);
	};

	// Stops the command being read: the server keeps it stopped, with no answer and no preview.
	const stop = async () => {
		const reading = readingRef.current;
		if (reading == null) return;
		setStopping(true);
		const res = await commandsApi.stop(tab, reading.id);
		setStopping(false);
		if (res.error || res.data?.stopped !== true) return;
		reading.stopped = true;
		setPending(null);
		await load();
	};

	const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
		if (event.key === 'Enter' && !event.shiftKey) {
			event.preventDefault();
			void send();
		}
	};

	const note = (entry: CommandHistoryEntry, text?: string) =>
		setNotes((held) => {
			const next = { ...held };
			if (text == null) delete next[entry.id];
			else next[entry.id] = text;
			return next;
		});

	const apply = async (entry: CommandHistoryEntry) => {
		if (entry.preview == null) return;
		setBusy(entry.id);
		note(entry);
		const res = await commandsApi.apply(tab, entry.preview);
		if (res.error) {
			note(
				entry,
				res.status === LOCKED
					? t('exploration.commands.previewKept', { message: res.message ?? '' })
					: (res.message ?? t('exploration.commands.nothingChanged')),
			);
		}
		await load();
		setBusy(null);
		if (!res.error) onApplied?.();
	};

	const cancel = async (entry: CommandHistoryEntry) => {
		if (entry.preview == null) return;
		setBusy(entry.id);
		note(entry);
		await commandsApi.cancel(tab, entry.preview);
		await load();
		setBusy(null);
	};

	const clear = async () => {
		setClearBusy(true);
		const res = await commandsApi.clear(tab);
		setClearBusy(false);
		if (res.error) {
			setClearError(res.message ?? t('exploration.commands.clearFailed'));
			return;
		}
		setEntries([]);
		setTotal(0);
		setNotes({});
		setFailed(null);
		setClearing(false);
	};

	if (!open) {
		return (
			<button
				type="button"
				aria-expanded={false}
				aria-label={t('exploration.commands.show')}
				onClick={toggle}
				className="flex h-full w-9 shrink-0 flex-col items-center gap-2 rounded-lg border border-border bg-card py-3 text-xs font-medium text-foreground transition-colors hover:border-primary hover:bg-primary/5"
			>
				<Icon name={IconName.ChatBubble} className="size-4 shrink-0 text-primary" />
				<span className="[writing-mode:vertical-rl]">
					{t('exploration.commands.title')}
				</span>
			</button>
		);
	}

	const empty = entries.length === 0 && pending == null && failed == null;
	return (
		<aside
			aria-label={t('exploration.commands.title')}
			className="flex h-full w-[380px] shrink-0 flex-col rounded-lg border border-border bg-card"
		>
			<header className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-3">
				<Icon name={IconName.ChatBubble} className="size-4 shrink-0 text-primary" />
				<h2 className="min-w-0 flex-1 truncate text-sm font-semibold text-foreground">
					{t('exploration.commands.title')}
				</h2>
				<Button
					theme={ButtonTheme.Minimal}
					size={Size.SMALL}
					type="button"
					disabled={entries.length === 0}
					onClick={() => {
						setClearError(null);
						setClearing(true);
					}}
				>
					{t('common.actions.clear')}
				</Button>
				<Button
					theme={ButtonTheme.IconNeutral}
					size={Size.SMALL}
					iconOnly
					type="button"
					aria-expanded
					aria-label={t('exploration.commands.hide')}
					onClick={toggle}
				>
					<Icon name={IconName.ChevronRight} />
				</Button>
			</header>
			<ol
				ref={listRef}
				aria-label={t('exploration.commands.messages')}
				className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-3 py-3"
			>
				{total > entries.length && (
					<li className="self-center">
						<Button
							theme={ButtonTheme.Minimal}
							size={Size.SMALL}
							type="button"
							onClick={() => void loadEarlier()}
						>
							{t('exploration.commands.earlier')}
						</Button>
					</li>
				)}
				{loading && (
					<li className="text-xs text-muted-foreground">
						{t('exploration.commands.reading')}
					</li>
				)}
				{loadError != null && (
					<li role="alert" className="text-sm text-destructive-foreground">
						{loadError}
					</li>
				)}
				{!loading && empty && (
					<li className="flex flex-col gap-2 text-sm text-muted-foreground">
						<p>{t('exploration.commands.intro', { view: t(TAB_NAME[tab]) })}</p>
						<ul
							aria-label={t('exploration.commands.examples')}
							className="flex flex-wrap gap-1.5"
						>
							{COMMAND_EXAMPLES[tab].map((example) => (
								<li key={example}>
									<button
										type="button"
										onClick={() => {
											setDraft(example);
											inputRef.current?.focus();
										}}
										className="rounded-full border border-border bg-background px-2.5 py-1 text-left text-xs text-foreground transition-colors hover:border-primary hover:bg-primary/5"
									>
										{example}
									</button>
								</li>
							))}
						</ul>
					</li>
				)}
				{[...entries].reverse().map((entry) => (
					<CommandEntry
						key={entry.id}
						entry={entry}
						busy={busy === entry.id}
						note={notes[entry.id]}
						onApply={(chosen) => void apply(chosen)}
						onCancel={(chosen) => void cancel(chosen)}
					/>
				))}
				{failed != null && (
					<li className="flex flex-col gap-3">
						<MessageBubble
							message={{
								id: 'failed',
								role: 'user',
								content: failed.command,
								timestamp: failed.at,
							}}
						/>
						<p role="alert" className="text-sm text-destructive-foreground">
							{failed.message}
						</p>
					</li>
				)}
				{pending != null && (
					<li className="flex flex-col gap-3">
						<MessageBubble
							message={{
								id: 'pending',
								role: 'user',
								content: pending.command,
								timestamp: pending.at,
							}}
						/>
						<ThinkingMessage steps={[]} />
					</li>
				)}
			</ol>
			<form onSubmit={(event) => void send(event)} className="shrink-0 px-3 pb-3">
				<p className="flex items-center gap-1.5 pb-1.5 text-xs text-muted-foreground">
					<Icon name={IconName.Exploration} className="size-3.5 shrink-0" />
					<span className="min-w-0 truncate">
						{processName != null
							? t('exploration.commands.appliesToProcess', {
									view: t(TAB_NAME[tab]),
									process: processName,
								})
							: t('exploration.commands.appliesTo', { view: t(TAB_NAME[tab]) })}
					</span>
				</p>
				<div className="flex flex-col rounded-2xl border border-border bg-card p-2 transition-colors focus-within:border-primary">
					<textarea
						ref={inputRef}
						rows={2}
						aria-label={t('exploration.commands.command')}
						value={draft}
						placeholder={t('exploration.commands.placeholder')}
						onChange={(event) => setDraft(event.target.value)}
						onKeyDown={onKeyDown}
						className="min-h-12 w-full resize-none bg-transparent px-2 py-1.5 text-sm text-foreground outline-none placeholder:text-muted-foreground"
					/>
					<div className="flex items-center justify-between gap-2 pt-1">
						<span className="pl-2 text-xs text-muted-foreground">
							{pending != null
								? t('exploration.commands.readingOne')
								: t('exploration.commands.enterHint')}
						</span>
						{pending != null ? (
							<Button
								key="stop"
								theme={ButtonTheme.Secondary}
								size={Size.SMALL}
								iconOnly
								rounded
								type="button"
								disabled={stopping}
								onClick={() => void stop()}
								aria-label={t('exploration.commands.stop')}
							>
								<Icon name={IconName.Stop} className="size-3.5 fill-current" />
							</Button>
						) : (
							<Button
								key="send"
								theme={ButtonTheme.Primary}
								size={Size.SMALL}
								iconOnly
								rounded
								type="submit"
								disabled={draft.trim() === ''}
								aria-label={t('exploration.commands.send')}
							>
								<Icon name={IconName.Send} className="size-4" />
							</Button>
						)}
					</div>
				</div>
			</form>
			<ConfirmModal
				open={clearing}
				title={t('exploration.commands.clearTitle')}
				message={t('exploration.commands.clearMessage', { view: t(TAB_NAME[tab]) })}
				confirmLabel={t('common.actions.clear')}
				onConfirm={clear}
				onCancel={() => setClearing(false)}
				confirming={clearBusy}
				error={clearError}
			/>
		</aside>
	);
};
