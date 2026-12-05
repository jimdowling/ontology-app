// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useRef, useState, type FormEvent } from 'react';

import { commandsApi } from '@/api/commands';
import { Button } from '@/common/Button';
import { INPUT_CLASS } from '@/common/fieldClasses';
import { ButtonTheme, Size } from '@/enums/button';
import { CommandTab } from '@/enums/commands';
import type { CommandSkipped, PlannedOperation } from '@/types/commands';

/** Commands over the wwi order desk's handbook that show what each view takes. */
export const COMMAND_EXAMPLES: Record<CommandTab, string[]> = {
	[CommandTab.Taxonomy]: [
		'Backorder is a kind of Order line',
		'Pick wave is part of Order',
		'certify all',
	],
	[CommandTab.Processes]: [
		'rename the role Picker to Order picker',
		'add step 2 to Picking: Check the stock',
		'certify all in Picking',
	],
};

type PreviewStatus = 'open' | 'applying' | 'applied' | 'cancelled';

type Message =
	| { id: number; kind: 'command'; text: string }
	| { id: number; kind: 'answer'; text: string; error?: boolean }
	| {
			id: number;
			kind: 'preview';
			command: string;
			/** The server's id of the preview, which Apply sends. */
			preview: string;
			operations: PlannedOperation[];
			count: number;
			status: PreviewStatus;
	  }
	| { id: number; kind: 'outcome'; done: string[]; skipped: CommandSkipped[] };

/** A message before it has its id. */
type WithoutId<T> = T extends unknown ? Omit<T, 'id'> : never;

const storageKey = (tab: CommandTab) => `ontology-commands-${tab}`;

/** The conversation of this browser session, which is not kept as a chat. */
const stored = (tab: CommandTab): Message[] => {
	try {
		const raw = sessionStorage.getItem(storageKey(tab));
		return raw ? (JSON.parse(raw) as Message[]) : [];
	} catch {
		return [];
	}
};

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`;

type CommandPanelProps = {
	tab: CommandTab;
	/** The process open in the Processes view, which a command names by default. */
	processId?: string | null;
	/** After a command changed the ontology, so the view is read again. */
	onApplied?: () => void;
};

/** A docked chat in which a member changes the view with text commands, previewed before they are applied. */
export const CommandPanel = ({ tab, processId = null, onApplied }: CommandPanelProps) => {
	const [messages, setMessages] = useState<Message[]>(() => stored(tab));
	const [command, setCommand] = useState('');
	const [asking, setAsking] = useState(false);
	const [open, setOpen] = useState(true);
	const listRef = useRef<HTMLOListElement>(null);
	const nextId = useRef(messages.reduce((most, message) => Math.max(most, message.id), 0) + 1);

	useEffect(() => {
		sessionStorage.setItem(storageKey(tab), JSON.stringify(messages));
		listRef.current?.scrollTo?.({ top: listRef.current.scrollHeight });
	}, [tab, messages]);

	const add = (...added: WithoutId<Message>[]) =>
		setMessages((held) => [
			...held,
			...added.map((message) => ({ ...message, id: nextId.current++ }) as Message),
		]);

	const setStatus = (id: number, status: PreviewStatus) =>
		setMessages((held) =>
			held.map((message) =>
				message.id === id && message.kind === 'preview' ? { ...message, status } : message,
			),
		);

	const send = async (event: FormEvent) => {
		event.preventDefault();
		const text = command.trim();
		if (text === '' || asking) return;
		setCommand('');
		add({ kind: 'command', text });
		setAsking(true);
		const res = await commandsApi.interpret(tab, text, processId);
		setAsking(false);
		if (res.error) {
			add({ kind: 'answer', text: res.message ?? 'The command failed.', error: true });
			return;
		}
		add({ kind: 'answer', text: res.answer });
		if (res.preview != null && res.operations.length > 0) {
			add({
				kind: 'preview',
				command: text,
				preview: res.preview,
				operations: res.operations,
				count: res.count,
				status: 'open',
			});
		}
	};

	const apply = async (preview: Extract<Message, { kind: 'preview' }>) => {
		setStatus(preview.id, 'applying');
		const res = await commandsApi.apply(tab, preview.preview);
		if (res.error || res.data == null) {
			setStatus(preview.id, 'cancelled');
			add({ kind: 'answer', text: res.message ?? 'Nothing was changed.', error: true });
			return;
		}
		setStatus(preview.id, 'applied');
		add({ kind: 'outcome', done: res.data.done, skipped: res.data.skipped });
		onApplied?.();
	};

	return (
		<section
			aria-label="Commands"
			className="flex max-h-[45%] min-h-0 shrink-0 flex-col rounded-lg border border-border bg-card text-sm"
		>
			<header className="flex items-center justify-between gap-2 border-b border-border px-3 py-2">
				<span className="font-semibold text-foreground">Commands</span>
				<button
					type="button"
					aria-expanded={open}
					onClick={() => setOpen((shown) => !shown)}
					className="text-xs font-medium text-primary hover:text-primary-strong"
				>
					{open ? 'Hide' : 'Show'}
				</button>
			</header>
			{open && (
				<>
					<ol
						ref={listRef}
						aria-label="Command messages"
						className="min-h-0 flex-1 space-y-2 overflow-y-auto px-3 py-2"
					>
						{messages.length === 0 && (
							<li className="text-xs text-muted-foreground">
								Write what to change. Each command is shown first and changes
								nothing until you apply it.
							</li>
						)}
						{messages.map((message) => (
							<li key={message.id}>
								{message.kind === 'command' && (
									<p className="ml-auto w-fit max-w-[85%] rounded-lg bg-primary/15 px-2.5 py-1.5 text-foreground">
										{message.text}
									</p>
								)}
								{message.kind === 'answer' && (
									<p
										role={message.error ? 'alert' : undefined}
										className={
											message.error
												? 'text-destructive-foreground'
												: 'text-foreground'
										}
									>
										{message.text}
									</p>
								)}
								{message.kind === 'preview' && (
									<div
										aria-label="Preview"
										className="rounded-md border border-border bg-muted/40 p-2"
									>
										<ul className="list-disc space-y-0.5 pl-4 text-foreground">
											{message.operations.map((operation, index) => (
												<li key={index}>{operation.summary}</li>
											))}
										</ul>
										<div className="mt-2 flex items-center gap-2">
											{message.status === 'open' ||
											message.status === 'applying' ? (
												<>
													<Button
														theme={ButtonTheme.Primary}
														size={Size.SMALL}
														type="button"
														loading={message.status === 'applying'}
														onClick={() => void apply(message)}
													>
														Apply
													</Button>
													<Button
														theme={ButtonTheme.Secondary}
														size={Size.SMALL}
														type="button"
														disabled={message.status === 'applying'}
														onClick={() =>
															setStatus(message.id, 'cancelled')
														}
													>
														Cancel
													</Button>
													<span className="text-xs text-muted-foreground">
														{plural(message.count, 'object')}
													</span>
												</>
											) : (
												<span className="text-xs text-muted-foreground">
													{message.status === 'applied'
														? 'Applied'
														: 'Cancelled'}
												</span>
											)}
										</div>
									</div>
								)}
								{message.kind === 'outcome' && (
									<div className="text-foreground">
										<p>
											{message.done.length > 0
												? `Done: ${message.done.join('; ')}.`
												: 'Nothing was changed.'}
										</p>
										{message.skipped.map((skipped, index) => (
											<p key={index} className="text-muted-foreground">
												Skipped {skipped.summary}: {skipped.reason}
											</p>
										))}
									</div>
								)}
							</li>
						))}
						{asking && (
							<li className="text-xs text-muted-foreground">
								Reading the command...
							</li>
						)}
					</ol>
					<form onSubmit={send} className="flex gap-2 border-t border-border px-3 py-2">
						<input
							aria-label="Command"
							className={INPUT_CLASS}
							value={command}
							placeholder="Such as: certify all"
							onChange={(event) => setCommand(event.target.value)}
						/>
						<Button
							theme={ButtonTheme.Primary}
							size={Size.REGULAR}
							type="submit"
							disabled={asking || command.trim() === ''}
						>
							Send
						</Button>
					</form>
					<p className="flex flex-wrap items-center gap-x-2 gap-y-1 px-3 pb-2 text-xs text-muted-foreground">
						Examples:
						{COMMAND_EXAMPLES[tab].map((example) => (
							<button
								key={example}
								type="button"
								onClick={() => setCommand(example)}
								className="text-primary hover:text-primary-strong"
							>
								{example}
							</button>
						))}
					</p>
				</>
			)}
		</section>
	);
};
