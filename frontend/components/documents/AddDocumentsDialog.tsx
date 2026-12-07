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
	classLabel,
	classOf,
	fileName,
	jobErrorTitle,
	kindsOf,
	selectionWarning,
} from '@/lib/documents';
import { t, tx } from '@/lib/i18n';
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
			throw new Error(res.message ?? t('documents.add.notCounted'));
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
	const passages = t('documents.count.passages', { count: count.passages_estimate });
	const estimate = dir
		? t('documents.add.estimateDirectory', { passages })
		: t('documents.add.estimateFile', { passages });
	if (!dir)
		return count.readable > 0
			? t('documents.add.fileReadable', { estimate })
			: t('documents.add.fileUnreadable');
	return t('documents.add.directoryReadable', {
		count: count.files,
		readable: count.readable,
		estimate,
	});
};

const judgedText = ({ read, of }: { read: number; of: number }, dir: boolean): string => {
	if (!dir) return read > 0 ? t('documents.add.judgedByText') : t('documents.add.judgedByName');
	if (read === of) return t('documents.add.judgedDirectoryByText', { count: of });
	if (read === 0) return t('documents.add.judgedDirectoryByNames', { count: of });
	return t('documents.add.judgedDirectoryMixed', { count: of, read, unread: of - read });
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
			setProblem(res.message ?? t('documents.patterns.notMade'));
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
				{t('documents.add.includeSubdirectories')}
			</label>
			<div className="flex flex-wrap items-center gap-2">
				<input
					className={`${INPUT_CLASS} max-w-md`}
					value={request}
					placeholder={t('documents.patterns.requestPlaceholder')}
					aria-label={t('documents.patterns.requestLabel', { name })}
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
					{t('documents.patterns.turnInto')}
				</Button>
				<Button
					theme={ButtonTheme.Minimal}
					size={Size.SMALL}
					type="button"
					onClick={() => setEditing((current) => !current)}
				>
					{editing ? t('documents.patterns.hide') : t('documents.patterns.edit')}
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
					aria-label={t('documents.patterns.proposalLabel', { name })}
				>
					<p className="text-xs text-foreground">{proposal.explanation}</p>
					<Chips label={t('documents.patterns.only')} patterns={proposal.include} />
					<Chips label={t('documents.patterns.leaveOut')} patterns={proposal.exclude} />
					<p className="text-xs text-muted-foreground">
						{t('documents.patterns.matchCount', {
							count: proposal.count.files,
							readable: proposal.count.readable,
						})}
						{proposal.count.matched_sample.length > 0 &&
							t('documents.patterns.suchAs', {
								files: proposal.count.matched_sample.slice(0, 3).join(', '),
							})}
						{proposal.count.left_out_sample.length > 0 &&
							t('documents.patterns.leftOut', {
								files: proposal.count.left_out_sample.slice(0, 3).join(', '),
							})}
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
						{t('documents.patterns.useThese')}
					</Button>
				</div>
			)}
			{(item.include.length > 0 || item.exclude.length > 0) && !editing && (
				<div className="flex flex-wrap gap-3">
					<Chips label={t('documents.patterns.only')} patterns={item.include} />
					<Chips label={t('documents.patterns.leaveOut')} patterns={item.exclude} />
				</div>
			)}
			{editing && (
				<div className="grid gap-2 sm:grid-cols-2">
					{(['include', 'exclude'] as const).map((key) => (
						<label key={key} className="space-y-1 text-xs text-muted-foreground">
							<span>
								{key === 'include'
									? t('documents.patterns.onlyEach')
									: t('documents.patterns.leaveOutEach')}
							</span>
							<textarea
								className={`${TEXTAREA_CLASS} font-mono text-xs`}
								defaultValue={item[key].join('\n')}
								aria-label={
									key === 'include'
										? t('documents.patterns.onlyOf', { name })
										: t('documents.patterns.leaveOutOf', { name })
								}
								onChange={(event) =>
									onChange({ ...item, [key]: lines(event.target.value) })
								}
							/>
						</label>
					))}
					<p className="text-xs text-muted-foreground sm:col-span-2">
						{tx('documents.patterns.help', {
							star: <code>*</code>,
							slash: <code>/</code>,
							question: <code>?</code>,
						})}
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
				setProblem(res.message ?? t('documents.add.notClassified'));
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
						? t('documents.add.directoryReason', {
								votes: votes.get(kind) ?? 0,
								answers: answers.length,
								kind: classLabel(kind),
							})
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
			setProblem(res.message ?? t('documents.add.notAdded'));
			return;
		}
		const job = res.job ?? null;
		if (job?.error)
			notify.error(
				t('documents.add.added'),
				t('documents.job.errorDetail', { title: jobErrorTitle(job), error: job.error }),
			);
		else if (job?.started) notify.success(t('documents.add.addedJobStarted'));
		else notify.success(t('documents.add.added'), t('documents.add.addedRunUnderWay'));
		void queryClient.invalidateQueries({ queryKey: ['document-entries'] });
		void queryClient.invalidateQueries({ queryKey: ['documents'] });
		onAdded?.(job);
		close();
	};

	const selected = new Set(items.map((item) => item.path));

	return (
		<Modal open={open} onClose={close} className="w-full max-w-3xl">
			<ModalTitle onClose={close}>{t('documents.add.title')}</ModalTitle>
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
							{t('documents.add.classify')}
						</Button>
					)}
					<label className="flex items-center gap-2 text-xs text-foreground">
						<input
							type="checkbox"
							className={CHECKBOX_CLASS}
							checked={readText}
							onChange={(event) => setReadText(event.target.checked)}
						/>
						{t('documents.add.readBeginning')}
					</label>
				</div>
				<p className="text-xs text-muted-foreground">
					{t('documents.add.classifyHelp', { characters: 2000 })}
				</p>
				{items.length > 0 && (
					<>
						<ul aria-label={t('documents.add.chosenFiles')} className="space-y-2">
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
												aria-label={t('documents.add.whatItIs', {
													name: fileName(item.path),
												})}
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
												<option value="">
													{t('documents.add.chooseWhat')}
												</option>
												{Object.values(DocumentClass).map((kind) => (
													<option key={kind} value={kind}>
														{classLabel(kind)}
													</option>
												))}
											</select>
											<Button
												theme={ButtonTheme.IconNeutral}
												size={Size.SMALL}
												iconOnly
												type="button"
												aria-label={t('documents.add.removeItem', {
													path: item.path,
												})}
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
													: t('documents.add.counting'))}
											{found?.count?.truncated &&
												t('documents.files.listingStopped', {
													limit: 10000,
												})}
										</p>
									</li>
								);
							})}
						</ul>
						<p className="text-sm text-foreground">
							{t('documents.add.willBeIndexed', {
								files: t('documents.count.files', { count: readable }),
								passages: t('documents.count.passages', { count: passages }),
							})}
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
				<p className="text-xs text-muted-foreground">{t('documents.indexedHelp')}</p>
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
					{t('common.actions.cancel')}
				</Button>
				<Button
					theme={ButtonTheme.Primary}
					size={Size.REGULAR}
					type="button"
					disabled={!ready || adding}
					loading={adding}
					onClick={add}
				>
					{t('documents.add.addAndRead')}
				</Button>
			</ModalFooter>
		</Modal>
	);
};
