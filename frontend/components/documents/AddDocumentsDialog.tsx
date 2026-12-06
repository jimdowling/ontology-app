// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react';
import { useQueries, useQueryClient } from '@tanstack/react-query';

import { documentsApi } from '@/api/documents';
import { Button } from '@/common/Button';
import { CHECKBOX_CLASS, INPUT_CLASS, SELECT_CLASS, TEXTAREA_CLASS } from '@/common/fieldClasses';
import { Icon, IconName } from '@/common/icons';
import { Modal, ModalBody, ModalFooter, ModalTitle } from '@/common/modal/Modal';
import { notify } from '@/common/notifier';
import { ProjectFilePicker } from '@/components/documents/ProjectFilePicker';
import { ButtonTheme, Size } from '@/enums/button';
import { DocumentClass } from '@/enums/documents';
import { useDebouncedValue } from '@/hooks/useDebouncedValue';
import {
	CLASS_LABEL,
	INDEXED_HELP,
	classOf,
	fileName,
	jobErrorTitle,
	kindsOf,
	selectionWarning,
} from '@/lib/documents';
import { plural } from '@/lib/plural';
import type {
	DocumentsJob,
	FileCount,
	FilePatterns,
	FileSelection,
	ProjectFile,
} from '@/types/documents';

/** A file or directory the member chose, and what they say it is. */
export type ChosenItem = FileSelection & {
	/** Unique in the dialog: an item removed and chosen again is another item. */
	id: number;
	dir: boolean;
	kind: DocumentClass | null;
	/** The fast model's reason for `kind`; null once the member chose it. */
	reason: string | null;
	/**
	 * How many of the files the fast model was asked about it, `of`, it judged by
	 * their text rather than their names; null with `reason`.
	 */
	judged: { read: number; of: number } | null;
	/** Whether the member chose `kind`, which a later Classify leaves as it is. */
	chosen: boolean;
	/** Counts the changes to which files a directory selects; an answer for an earlier one is dropped. */
	revision: number;
};

/** Files of a directory classified to say what the directory is. */
const DIRECTORY_SAMPLE = 5;

const choose = (item: ProjectFile, id: number): ChosenItem => ({
	id,
	path: item.path,
	dir: item.dir,
	recursive: true,
	include: [],
	exclude: [],
	kind: null,
	reason: null,
	judged: null,
	chosen: false,
	revision: 0,
});

const selectionOf = ({ path, recursive, include, exclude }: ChosenItem): FileSelection => ({
	path,
	recursive,
	include,
	exclude,
});

/**
 * `next` in place of `item`: one that selects other files is a new revision,
 * whose kind the model is asked again unless the member chose it.
 */
const revised = (item: ChosenItem, next: ChosenItem): ChosenItem => {
	if (JSON.stringify(selectionOf(item)) === JSON.stringify(selectionOf(next))) return next;
	const asked = next.chosen ? {} : { kind: null, reason: null, judged: null };
	return { ...next, ...asked, revision: item.revision + 1 };
};

const countQuery = (selection: FileSelection) => ({
	queryKey: ['document-file-count', selection],
	queryFn: async (): Promise<FileCount> => {
		const res = await documentsApi.countFiles(selection);
		if (res.error || res.data == null)
			throw new Error(res.message ?? 'The files were not counted.');
		return res.data;
	},
	staleTime: 30_000,
});

const lines = (text: string): string[] =>
	text
		.split('\n')
		.map((line) => line.trim())
		.filter(Boolean);

/** What the count route says of a chosen item: what of it the documents job can read, and the passages its sizes suggest. */
const countText = (count: FileCount, dir: boolean): string => {
	const estimate = `about ${plural(count.passages_estimate, 'passage')}, estimated from ${dir ? 'their sizes' : 'its size'}`;
	if (!dir)
		return count.readable > 0
			? `The documents job can read it: ${estimate}`
			: 'The documents job cannot read it';
	return `The documents job can read ${count.readable} of its ${plural(count.files, 'file')}: ${estimate}`;
};

const judgedText = ({ read, of }: { read: number; of: number }, dir: boolean): string => {
	if (!dir)
		return read > 0 ? 'Classified by the beginning of its text' : 'Classified by its name only';
	if (read === of)
		return `Classified by the beginning of the text of ${plural(of, 'file')} in it`;
	if (read === 0) return `Classified by the names of ${plural(of, 'file')} in it`;
	return `Classified by the text of ${read} and the names of ${of - read} of ${plural(of, 'file')} in it`;
};

const Chips = ({ label, patterns }: { label: string; patterns: string[] }) =>
	patterns.length === 0 ? null : (
		<span className="flex flex-wrap items-center gap-1 text-xs">
			<span className="text-muted-foreground">{label}</span>
			{patterns.map((pattern) => (
				<code
					key={pattern}
					className="rounded-full border border-border bg-muted px-2 py-0.5 text-[11px] text-foreground"
				>
					{pattern}
				</code>
			))}
		</span>
	);

type DirectoryOptionsProps = {
	item: ChosenItem;
	onChange: (item: ChosenItem) => void;
};

/** Recursion and which files of a directory are read: in words, turned into patterns, or written. */
const DirectoryOptions = ({ item, onChange }: DirectoryOptionsProps) => {
	const [request, setRequest] = useState('');
	const [proposal, setProposal] = useState<FilePatterns | null>(null);
	const [asking, setAsking] = useState(false);
	const [problem, setProblem] = useState<string | null>(null);
	const [editing, setEditing] = useState(false);
	const name = fileName(item.path);

	const turnIntoPatterns = async () => {
		setAsking(true);
		const res = await documentsApi.patterns(item.path, item.recursive, request.trim());
		setAsking(false);
		if (res.error || res.data == null) {
			setProblem(res.message ?? 'The patterns were not made.');
			return;
		}
		setProblem(null);
		setProposal(res.data);
	};

	return (
		<div className="space-y-2 border-l-2 border-border pl-3">
			<label className="flex items-center gap-2 text-xs text-foreground">
				<input
					type="checkbox"
					className={CHECKBOX_CLASS}
					checked={item.recursive}
					onChange={(event) => onChange({ ...item, recursive: event.target.checked })}
				/>
				Include subdirectories
			</label>
			<div className="flex flex-wrap items-center gap-2">
				<input
					className={`${INPUT_CLASS} max-w-md`}
					value={request}
					placeholder="Which files, in your words, such as only the PDFs, not drafts"
					aria-label={`Which files of ${name}`}
					onChange={(event) => setRequest(event.target.value)}
				/>
				<Button
					theme={ButtonTheme.Outline}
					size={Size.SMALL}
					type="button"
					disabled={request.trim() === '' || asking}
					loading={asking}
					onClick={turnIntoPatterns}
				>
					Turn into patterns
				</Button>
				<Button
					theme={ButtonTheme.Minimal}
					size={Size.SMALL}
					type="button"
					onClick={() => setEditing((current) => !current)}
				>
					{editing ? 'Hide patterns' : 'Edit patterns'}
				</Button>
			</div>
			{problem && (
				<p role="alert" className="text-xs text-destructive-foreground">
					{problem}
				</p>
			)}
			{proposal != null && (
				<div
					className="space-y-1 rounded-lg border border-border bg-muted/50 p-2"
					aria-label={`Patterns for ${name}`}
				>
					<p className="text-xs text-foreground">{proposal.explanation}</p>
					<Chips label="Only:" patterns={proposal.include} />
					<Chips label="Leave out:" patterns={proposal.exclude} />
					<p className="text-xs text-muted-foreground">
						{proposal.count.readable} of {plural(proposal.count.files, 'file')} match
						{proposal.count.matched_sample.length > 0 &&
							`, such as ${proposal.count.matched_sample.slice(0, 3).join(', ')}`}
						{proposal.count.left_out_sample.length > 0 &&
							`; left out: ${proposal.count.left_out_sample.slice(0, 3).join(', ')}`}
					</p>
					<Button
						theme={ButtonTheme.Soft}
						size={Size.SMALL}
						type="button"
						onClick={() => {
							onChange({
								...item,
								include: proposal.include,
								exclude: proposal.exclude,
							});
							setProposal(null);
						}}
					>
						Use these
					</Button>
				</div>
			)}
			{(item.include.length > 0 || item.exclude.length > 0) && !editing && (
				<div className="flex flex-wrap gap-3">
					<Chips label="Only:" patterns={item.include} />
					<Chips label="Leave out:" patterns={item.exclude} />
				</div>
			)}
			{editing && (
				<div className="grid gap-2 sm:grid-cols-2">
					{(['include', 'exclude'] as const).map((key) => (
						<label key={key} className="space-y-1 text-xs text-muted-foreground">
							<span>
								{key === 'include'
									? 'Only, one pattern a line'
									: 'Leave out, one pattern a line'}
							</span>
							<textarea
								className={`${TEXTAREA_CLASS} font-mono text-xs`}
								defaultValue={item[key].join('\n')}
								aria-label={`${key === 'include' ? 'Only' : 'Leave out'} patterns of ${name}`}
								onChange={(event) =>
									onChange({ ...item, [key]: lines(event.target.value) })
								}
							/>
						</label>
					))}
					<p className="text-xs text-muted-foreground sm:col-span-2">
						A pattern is matched against a file&apos;s path below the directory:{' '}
						<code>*</code> also matches <code>/</code>, <code>?</code> one character,
						and matching is case-sensitive.
					</p>
				</div>
			)}
		</div>
	);
};

type AddDocumentsDialogProps = {
	open: boolean;
	onClose: () => void;
	/** Called once the entries are written, with the documents job as the request left it. */
	onAdded?: (job: DocumentsJob | null) => void;
};

/**
 * Choosing project files and directories to index: what each is, which files
 * of a directory, what they make, and adding them as `documents` entries of
 * `ontology.yaml`, which starts the documents job.
 */
export const AddDocumentsDialog = ({ open, onClose, onAdded }: AddDocumentsDialogProps) => {
	const queryClient = useQueryClient();
	const [items, setItems] = useState<ChosenItem[]>([]);
	const [readText, setReadText] = useState(true);
	const [running, setRunning] = useState(0);
	const [adding, setAdding] = useState(false);
	const [problem, setProblem] = useState<string | null>(null);

	const selections = useDebouncedValue(JSON.stringify(items.map(selectionOf)), 400);
	const parsed = useMemo(() => JSON.parse(selections) as FileSelection[], [selections]);
	const counted = useQueries({ queries: parsed.map(countQuery) });
	const counts = new Map<string, { count?: FileCount; error?: string }>();
	parsed.forEach((selection, index) => {
		const result = counted[index];
		counts.set(selection.path, {
			count: result?.data,
			error: result?.error?.message,
		});
	});
	const readable = items.reduce(
		(sum, item) => sum + (counts.get(item.path)?.count?.readable ?? 0),
		0,
	);
	const passages = items.reduce(
		(sum, item) => sum + (counts.get(item.path)?.count?.passages_estimate ?? 0),
		0,
	);
	const warning = selectionWarning(readable, passages);
	const ready =
		items.length > 0 &&
		items.every((item) => item.kind != null) &&
		selections === JSON.stringify(items.map(selectionOf));

	// What a classification reads when its request is about to go out, and
	// after its answer: the items and the text setting as they are then, and
	// whether the dialog was closed meanwhile.
	const itemsRef = useRef(items);
	const readTextRef = useRef(readText);
	const sessionRef = useRef(0);
	useEffect(() => {
		itemsRef.current = items;
	}, [items]);
	useEffect(() => {
		readTextRef.current = readText;
	}, [readText]);

	const close = () => {
		sessionRef.current += 1;
		setItems([]);
		setRunning(0);
		setProblem(null);
		onClose();
	};

	const lastId = useRef(0);
	/** The revision of each item a run has asked about, so that the automatic run asks once for each. */
	const asked = useRef(new Map<number, number>());
	const classifying = running > 0;

	const toggle = (file: ProjectFile) => {
		if (items.some((other) => other.path === file.path)) {
			setItems((current) => current.filter((other) => other.path !== file.path));
			return;
		}
		lastId.current += 1;
		const item = choose(file, lastId.current);
		setItems((current) => [...current, item]);
	};

	const change = (next: ChosenItem) =>
		setItems((current) =>
			current.map((item) => (item.path === next.path ? revised(item, next) : item)),
		);

	/**
	 * Asks the fast model what each item of `batch` is: a file by its own
	 * sample, a directory by its first matched files. Only items still
	 * chosen, at the revision sampled and with a kind the member has not
	 * chosen, are asked about and answered, with the text setting as it is
	 * when the request goes out; nothing is sent or applied once the dialog
	 * closed.
	 */
	const classify = async (batch: ChosenItem[]) => {
		const session = sessionRef.current;
		const open = () => sessionRef.current === session;
		const wanted = (id: number, revision: number) => {
			const item = itemsRef.current.find((found) => found.id === id);
			return item != null && !item.chosen && item.revision === revision;
		};
		batch.forEach((item) => asked.current.set(item.id, item.revision));
		setRunning((count) => count + 1);
		try {
			const samples = await Promise.all(
				batch.map(async (item): Promise<[number, number, string[]]> => {
					if (!item.dir) return [item.id, item.revision, [item.path]];
					const count = await queryClient
						.fetchQuery(countQuery(selectionOf(item)))
						.catch(() => null);
					const sample = count?.matched_sample ?? [];
					return [
						item.id,
						item.revision,
						sample.slice(0, DIRECTORY_SAMPLE).map((below) => `${item.path}/${below}`),
					];
				}),
			);
			if (!open()) return;
			const live = samples.filter(([id, revision]) => wanted(id, revision));
			const sampled = new Map(live.map(([id, revision, paths]) => [id, { revision, paths }]));
			const paths = [...new Set(live.flatMap(([, , below]) => below))];
			if (paths.length === 0) return;
			const res = await documentsApi.classify(paths, readTextRef.current);
			if (!open()) return;
			if (res.error || res.data == null) {
				setProblem(res.message ?? 'The files were not classified.');
				return;
			}
			setProblem(null);
			const byPath = new Map(res.data.map((found) => [found.path, found]));
			setItems((current) =>
				current.map((item) => {
					const asked = sampled.get(item.id);
					if (item.chosen || asked == null || asked.revision !== item.revision)
						return item;
					const answers = asked.paths
						.map((path) => byPath.get(path))
						.filter((found) => found != null);
					if (answers.length === 0) return item;
					const votes = new Map<DocumentClass, number>();
					answers.forEach((found) => {
						const kind = classOf(found.kinds);
						if (kind != null) votes.set(kind, (votes.get(kind) ?? 0) + 1);
					});
					const [kind] = [...votes.entries()].sort((a, b) => b[1] - a[1])[0] ?? [null];
					if (kind == null) return item;
					const reason = item.dir
						? `${votes.get(kind)} of ${answers.length} of its files read as ${CLASS_LABEL[kind]}`
						: answers[0].reason;
					const read = answers.filter((found) => found.read).length;
					return { ...item, kind, reason, judged: { read, of: answers.length } };
				}),
			);
		} finally {
			if (open()) setRunning((count) => count - 1);
		}
	};

	// The items chosen, or selecting other files, since the last run, once
	// the choice has settled, so that files chosen one after the other go in
	// one request.
	const classifyAdded = useEffectEvent(() => {
		const added = items.filter(
			(item) => !item.chosen && asked.current.get(item.id) !== item.revision,
		);
		if (added.length > 0) void classify(added);
	});
	useEffect(() => classifyAdded(), [selections]);

	const add = async () => {
		setAdding(true);
		const res = await documentsApi.addEntries(
			items.map((item) => ({
				path: item.path,
				kinds: kindsOf(item.kind as DocumentClass),
				recursive: item.recursive,
				include: item.include,
				exclude: item.exclude,
			})),
			true,
		);
		setAdding(false);
		if (res.error || res.data == null) {
			setProblem(res.message ?? 'The documents were not added.');
			return;
		}
		const job = res.job ?? null;
		if (job?.error) notify.error('Documents added', `${jobErrorTitle(job)}: ${job.error}`);
		else if (job?.started) notify.success('Documents added; the documents job started');
		else
			notify.success(
				'Documents added',
				'A documents run is under way; the next one reads them.',
			);
		void queryClient.invalidateQueries({ queryKey: ['document-entries'] });
		void queryClient.invalidateQueries({ queryKey: ['documents'] });
		onAdded?.(job);
		close();
	};

	const selected = new Set(items.map((item) => item.path));

	return (
		<Modal open={open} onClose={close} className="w-full max-w-3xl">
			<ModalTitle onClose={close}>Add files for indexing</ModalTitle>
			<ModalBody>
				<ProjectFilePicker selected={selected} onToggle={toggle} />
				<div className="flex flex-wrap items-center gap-3">
					{items.length > 0 && (
						<Button
							theme={ButtonTheme.Outline}
							size={Size.SMALL}
							type="button"
							loading={classifying}
							disabled={classifying || items.every((item) => item.chosen)}
							onClick={() => classify(items.filter((item) => !item.chosen))}
						>
							Classify
						</Button>
					)}
					<label className="flex items-center gap-2 text-xs text-foreground">
						<input
							type="checkbox"
							className={CHECKBOX_CLASS}
							checked={readText}
							onChange={(event) => setReadText(event.target.checked)}
						/>
						Read the beginning of each file
					</label>
				</div>
				<p className="text-xs text-muted-foreground">
					Each file or directory you choose is classified as you choose it: its name, and
					the first 2,000 characters of its text, go to the system&apos;s fast model,
					before personal data is removed. Clear Read the beginning of each file to send
					names only. Classify asks again for every item whose kind you have not chosen.
				</p>
				{items.length > 0 && (
					<>
						<ul aria-label="Chosen files" className="space-y-2">
							{items.map((item) => {
								const found = counts.get(item.path);
								return (
									<li
										key={item.path}
										className="space-y-2 rounded-lg border border-border bg-card p-3"
									>
										<div className="flex flex-wrap items-center gap-2">
											<Icon
												name={
													item.dir ? IconName.Folder : IconName.Document
												}
												className="size-4 shrink-0 text-muted-foreground"
											/>
											<span className="min-w-0 flex-1 font-mono text-xs wrap-anywhere">
												{item.path}
											</span>
											<select
												className={SELECT_CLASS}
												value={item.kind ?? ''}
												aria-label={`What ${fileName(item.path)} is`}
												onChange={(event) =>
													change({
														...item,
														kind: (event.target.value ||
															null) as DocumentClass | null,
														reason: null,
														judged: null,
														chosen: event.target.value !== '',
													})
												}
											>
												<option value="">Choose what it is</option>
												{Object.values(DocumentClass).map((kind) => (
													<option key={kind} value={kind}>
														{CLASS_LABEL[kind]}
													</option>
												))}
											</select>
											<Button
												theme={ButtonTheme.IconNeutral}
												size={Size.SMALL}
												iconOnly
												type="button"
												aria-label={`Remove ${item.path}`}
												onClick={() =>
													setItems((current) =>
														current.filter(
															(other) => other.path !== item.path,
														),
													)
												}
											>
												<Icon name={IconName.Close} className="size-4" />
											</Button>
										</div>
										{item.reason != null && (
											<p className="text-xs text-muted-foreground">
												{item.reason}
											</p>
										)}
										{item.judged != null && (
											<p className="text-xs text-muted-foreground">
												{judgedText(item.judged, item.dir)}
											</p>
										)}
										{item.dir && (
											<DirectoryOptions item={item} onChange={change} />
										)}
										<p className="text-xs text-muted-foreground">
											{found?.error ??
												(found?.count != null
													? countText(found.count, item.dir)
													: 'Counting…')}
											{found?.count?.truncated &&
												'; the listing stopped at 10,000 files'}
										</p>
									</li>
								);
							})}
						</ul>
						<p className="text-sm text-foreground">
							{plural(readable, 'file')}, about {plural(passages, 'passage')}, will be
							indexed for search.
						</p>
						{warning != null && (
							<p
								role="status"
								className={`rounded-lg border px-3 py-2 text-xs text-warning-foreground ${
									warning.strong
										? 'border-warning bg-warning/20'
										: 'border-warning/40 bg-warning/10'
								}`}
							>
								{warning.text}
							</p>
						)}
					</>
				)}
				<p className="text-xs text-muted-foreground">{INDEXED_HELP}</p>
				{problem && (
					<p
						role="alert"
						className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive-foreground"
					>
						{problem}
					</p>
				)}
			</ModalBody>
			<ModalFooter>
				<Button
					theme={ButtonTheme.Secondary}
					size={Size.REGULAR}
					type="button"
					onClick={close}
				>
					Cancel
				</Button>
				<Button
					theme={ButtonTheme.Primary}
					size={Size.REGULAR}
					type="button"
					disabled={!ready || adding}
					loading={adding}
					onClick={add}
				>
					Add and read now
				</Button>
			</ModalFooter>
		</Modal>
	);
};
