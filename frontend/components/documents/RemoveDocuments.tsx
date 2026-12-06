// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';

import { DOCUMENT_REMOVE_LIMIT, documentsApi } from '@/api/documents';
import { Button } from '@/common/Button';
import { CHECKBOX_CLASS } from '@/common/fieldClasses';
import { ConfirmModal } from '@/common/modal/ConfirmModal';
import { notify } from '@/common/notifier';
import { ButtonTheme, Size } from '@/enums/button';
import { DocumentState } from '@/enums/documents';
import { fileName, itemKindLabel } from '@/lib/documents';
import { plural } from '@/lib/plural';
import type { DocumentSummary, DocumentsJob, RemovalCounts } from '@/types/documents';

/** The files chosen for removal, and why each the last removal left was not removed. */
export type DocumentSelection = {
	selected: ReadonlySet<string>;
	failed: ReadonlyMap<string, string>;
	toggle: (id: string, on: boolean) => void;
	/** After a removal: the files it removed leave the selection, the others stay with the reason. */
	settle: (removed: string[], failed: Map<string, string>) => void;
	clear: () => void;
};

/** Whether a file may be chosen: one already leaving at the next run may not. */
export const removable = (document: DocumentSummary) => document.state !== DocumentState.Removing;

export const useDocumentSelection = (): DocumentSelection => {
	const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set());
	const [failed, setFailed] = useState<ReadonlyMap<string, string>>(() => new Map());
	return {
		selected,
		failed,
		toggle: (id, on) =>
			setSelected((held) => {
				const next = new Set(held);
				if (on) next.add(id);
				else next.delete(id);
				return next;
			}),
		settle: (removed, reasons) => {
			setSelected((held) => new Set([...held].filter((id) => !removed.includes(id))));
			setFailed(reasons);
		},
		clear: () => {
			setSelected(new Set());
			setFailed(new Map());
		},
	};
};

type RemovalCheckboxProps = {
	document: DocumentSummary;
	selection: DocumentSelection;
};

export const RemovalCheckbox = ({ document, selection }: RemovalCheckboxProps) => (
	<input
		type="checkbox"
		className={CHECKBOX_CLASS}
		aria-label={`Select ${document.name ?? fileName(document.path)}`}
		disabled={!removable(document)}
		checked={selection.selected.has(document.id)}
		// Inside a row whose click opens the file's details.
		onClick={(event) => event.stopPropagation()}
		onChange={(event) => selection.toggle(document.id, event.target.checked)}
	/>
);

type Outcome = {
	counts: RemovalCounts | null;
	removed: string[];
	/** Each id not removed, with the reason. */
	failed: Map<string, string>;
	job: DocumentsJob | null;
};

const added = (sum: RemovalCounts | null, next: RemovalCounts | null): RemovalCounts | null => {
	if (next == null) return sum;
	if (sum == null) return next;
	const removed = { ...sum.removed };
	for (const [kind, count] of Object.entries(next.removed))
		removed[kind] = (removed[kind] ?? 0) + count;
	return {
		files: sum.files + next.files,
		passages: sum.passages + next.passages,
		removed,
		statements: sum.statements + next.statements,
		certified: sum.certified + next.certified,
		shared: sum.shared + next.shared,
		kept: sum.kept + next.kept,
	};
};

/**
 * Sends the ids `DOCUMENT_REMOVE_LIMIT` at a time, stopping at the first batch that fails, which
 * each id not yet sent fails with; a dry run's counts are the sum of its batches'.
 */
const sendInBatches = async (ids: string[], dryRun: boolean): Promise<Outcome> => {
	const outcome: Outcome = { counts: null, removed: [], failed: new Map(), job: null };
	for (let start = 0; start < ids.length; start += DOCUMENT_REMOVE_LIMIT) {
		const res = await documentsApi.remove(
			ids.slice(start, start + DOCUMENT_REMOVE_LIMIT),
			dryRun,
		);
		if (res.error || res.data == null) {
			const reason = res.message ?? 'The files could not be removed.';
			for (const id of ids.slice(start)) outcome.failed.set(id, reason);
			break;
		}
		outcome.counts = added(outcome.counts, res.data.counts);
		outcome.job ??= res.job ?? null;
		for (const file of res.data.files) {
			if (file.leaves && file.id != null) outcome.removed.push(file.id);
			else outcome.failed.set(file.id ?? file.asked, file.reason ?? 'It was not removed.');
		}
	}
	return outcome;
};

/** The removed statements by kind, as `2 Terms, 1 Business rule`. */
const byKind = (removed: Record<string, number>) =>
	Object.entries(removed)
		.filter(([, count]) => count > 0)
		.sort(([a], [b]) => itemKindLabel(a).localeCompare(itemKindLabel(b)))
		.map(([kind, count]) => `${itemKindLabel(kind)} ${count.toLocaleString('en')}`)
		.join(', ');

/** What the dry run said removing the files takes out of the index and the graph, and keeps. */
export const RemovalSummary = ({ counts }: { counts: RemovalCounts }) => (
	<div className="space-y-2" aria-label="What leaves">
		<p>
			{plural(counts.files, 'file')} leave the index and the ontology. The files stay in the
			project&apos;s file system.
		</p>
		<p>
			Leaving: {plural(counts.passages, 'passage')} and{' '}
			{plural(counts.statements, 'statement')}
			{counts.statements > 0 ? ` (${byKind(counts.removed)})` : ''}.
		</p>
		{counts.certified > 0 && (
			<p>
				Staying: {plural(counts.certified, 'certified statement')}, which{' '}
				{counts.certified === 1
					? 'loses its source and keeps its'
					: 'lose their source and keep their'}{' '}
				certification.
			</p>
		)}
		{counts.shared > 0 && (
			<p>
				{plural(counts.shared, 'statement')} other documents state too{' '}
				{counts.shared === 1 ? 'stays' : 'stay'} with a source fewer.
			</p>
		)}
		{counts.kept > 0 && (
			<p>
				{plural(counts.kept, 'statement')} a person rejected or edited{' '}
				{counts.kept === 1 ? 'stays' : 'stay'}.
			</p>
		)}
	</div>
);

type RemoveBarProps = {
	/** The files listed, by which the selection's ids are named. */
	documents: DocumentSummary[];
	selection: DocumentSelection;
};

/**
 * The count of files chosen and Remove, which first counts what leaves with a dry run and asks to
 * confirm; the removal then starts the documents job, whose run takes the files out, and files it
 * could not remove stay chosen with the reason.
 */
export const RemoveBar = ({ documents, selection }: RemoveBarProps) => {
	const queryClient = useQueryClient();
	const [open, setOpen] = useState(false);
	const [counts, setCounts] = useState<RemovalCounts | null>(null);
	const [error, setError] = useState<string | null>(null);
	const [busy, setBusy] = useState(false);
	const ids = documents.filter((d) => selection.selected.has(d.id)).map((d) => d.id);
	const names = new Map(documents.map((d) => [d.id, d.name ?? fileName(d.path)]));
	const failures = [...selection.failed].filter(([id]) => selection.selected.has(id));

	const count = async () => {
		setBusy(true);
		setError(null);
		const outcome = await sendInBatches(ids, true);
		setBusy(false);
		const refused = [...outcome.failed.values()];
		if (outcome.counts == null || refused.length === ids.length)
			setError(refused[0] ?? 'What leaves could not be counted.');
		setCounts(outcome.counts);
	};

	const start = () => {
		setOpen(true);
		setCounts(null);
		void count();
	};

	const remove = async () => {
		if (counts == null) {
			await count();
			return;
		}
		setBusy(true);
		const outcome = await sendInBatches(ids, false);
		setBusy(false);
		setOpen(false);
		selection.settle(outcome.removed, outcome.failed);
		void queryClient.invalidateQueries({ queryKey: ['document-entries'] });
		void queryClient.invalidateQueries({ queryKey: ['documents'] });
		const title = `${plural(outcome.removed.length, 'file')} leaving`;
		const job =
			outcome.job == null
				? ''
				: outcome.job.started
					? 'The documents job started and takes them out.'
					: 'A documents run is under way: the next one takes them out.';
		if (outcome.failed.size > 0)
			notify.error(
				title,
				`${plural(outcome.failed.size, 'file')} not removed: the reason is under the list. ${job}`,
			);
		else notify.success(title, job);
	};

	if (selection.selected.size === 0 && failures.length === 0) return null;
	return (
		<div className="space-y-1 rounded-md border border-border bg-muted/50 px-3 py-2 text-xs">
			<div className="flex flex-wrap items-center gap-2">
				<span className="text-foreground">{ids.length} selected</span>
				<div className="ml-auto flex items-center gap-2">
					<Button
						theme={ButtonTheme.Minimal}
						size={Size.SMALL}
						type="button"
						onClick={selection.clear}
					>
						Clear
					</Button>
					<Button
						theme={ButtonTheme.DangerSubtle}
						size={Size.SMALL}
						type="button"
						disabled={ids.length === 0}
						onClick={start}
					>
						Remove
					</Button>
				</div>
			</div>
			{failures.length > 0 && (
				<ul aria-label="Not removed" className="space-y-0.5 text-destructive-foreground">
					{failures.map(([id, reason]) => (
						<li key={id}>
							{names.get(id) ?? id}: {reason}
						</li>
					))}
				</ul>
			)}
			<ConfirmModal
				open={open}
				title={`Remove ${plural(ids.length, 'file')}?`}
				message={
					counts != null ? (
						<RemovalSummary counts={counts} />
					) : busy ? (
						'Counting what leaves the index and the ontology...'
					) : null
				}
				confirmLabel={counts == null ? 'Count again' : 'Remove'}
				confirming={busy}
				error={error}
				onConfirm={remove}
				onCancel={() => setOpen(false)}
				className="w-full max-w-md"
			/>
		</div>
	);
};
