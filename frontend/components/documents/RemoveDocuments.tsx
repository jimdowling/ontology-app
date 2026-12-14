// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';

import { DOCUMENT_REMOVE_LIMIT, documentsApi } from '@/api/documents';
import { Button } from '@/common/Button';
import { CHECKBOX_CLASS } from '@/common/fieldClasses';
import { ConfirmModal } from '@/common/modal/ConfirmModal';
import { notify } from '@/common/notifier';
import { DeleteFiles } from '@/components/documents/DeleteDocuments';
import { Permission } from '@/enums/auth';
import { ButtonTheme, Size } from '@/enums/button';
import { DocumentState } from '@/enums/documents';
import { useMe } from '@/hooks/useMe';
import { fileName, jobErrorTitle, kindCountsLabel } from '@/lib/documents';
import { t } from '@/lib/i18n';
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

/** Whether Remove takes a file: not one already leaving, nor one whose file is deleted or about to be. */
export const removable = (document: DocumentSummary) =>
	document.state !== DocumentState.Removing &&
	document.state !== DocumentState.Deleting &&
	document.state !== DocumentState.Deleted;

/**
 * Whether a file may be chosen: one Remove takes, and, by a member who may delete files, one whose
 * file is deleted, of which Delete files takes what stays.
 */
const selectable = (document: DocumentSummary, canDelete: boolean) =>
	removable(document) || (canDelete && document.state === DocumentState.Deleted);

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

export const RemovalCheckbox = ({ document, selection }: RemovalCheckboxProps) => {
	const { can } = useMe();
	return (
		<input
			type="checkbox"
			className={CHECKBOX_CLASS}
			aria-label={t('documents.remove.selectFile', {
				name: document.name ?? fileName(document.path),
			})}
			disabled={!selectable(document, can(Permission.DocumentDelete))}
			checked={selection.selected.has(document.id)}
			// Inside a row whose click opens the file's details.
			onClick={(event) => event.stopPropagation()}
			onChange={(event) => selection.toggle(document.id, event.target.checked)}
		/>
	);
};

type Outcome = {
	counts: RemovalCounts | null;
	removed: string[];
	/** Each id not removed, with the reason. */
	failed: Map<string, string>;
	job: DocumentsJob | null;
};

/** Sends `ids`, at most `DOCUMENT_REMOVE_LIMIT`, in one request; when it fails, each id fails with its reason. */
const send = async (ids: string[], dryRun: boolean): Promise<Outcome> => {
	const outcome: Outcome = { counts: null, removed: [], failed: new Map(), job: null };
	const res = await documentsApi.remove(ids, dryRun);
	if (res.error || res.data == null) {
		const reason = res.message ?? t('documents.remove.failed');
		for (const id of ids) outcome.failed.set(id, reason);
		return outcome;
	}
	outcome.counts = res.data.counts;
	outcome.job = res.job ?? null;
	for (const file of res.data.files) {
		if (file.leaves && file.id != null) outcome.removed.push(file.id);
		else
			outcome.failed.set(
				file.id ?? file.asked,
				file.reason ?? t('documents.remove.fileNotRemoved'),
			);
	}
	return outcome;
};

/** What the removal says of the documents job: started, a run under way, or why it did not start. */
const jobNotice = (job: DocumentsJob | null): string => {
	if (job == null) return '';
	if (job.error)
		return t('documents.job.errorDetail', { title: jobErrorTitle(job), error: job.error });
	if (job.started) return t('documents.remove.jobStarted');
	if (job.running) return t('documents.remove.runUnderWay');
	return t('documents.job.notStarted');
};

/** What the dry run said removing the files takes out of the index and the graph, and keeps. */
export const RemovalSummary = ({ counts }: { counts: RemovalCounts }) => (
	<div className="space-y-2" aria-label={t('documents.remove.whatLeaves')}>
		<p>{t('documents.remove.filesLeave', { count: counts.files })}</p>
		<p>
			{counts.statements > 0
				? t('documents.remove.leavingByKind', {
						passages: t('documents.count.passages', { count: counts.passages }),
						statements: t('documents.count.statements', { count: counts.statements }),
						kinds: kindCountsLabel(counts.removed),
					})
				: t('documents.remove.leaving', {
						passages: t('documents.count.passages', { count: counts.passages }),
						statements: t('documents.count.statements', { count: counts.statements }),
					})}
		</p>
		{counts.certified > 0 && (
			<p>{t('documents.remove.staying', { count: counts.certified })}</p>
		)}
		{counts.shared > 0 && <p>{t('documents.remove.shared', { count: counts.shared })}</p>}
		{counts.kept > 0 && <p>{t('documents.remove.kept', { count: counts.kept })}</p>}
	</div>
);

type RemoveBarProps = {
	/** The files listed, by which the selection's ids are named. */
	documents: DocumentSummary[];
	selection: DocumentSelection;
};

/**
 * The count of files chosen and Remove, which counts what leaves of the first `DOCUMENT_REMOVE_LIMIT`
 * of them with one dry run and asks to confirm removing exactly the files it said leave; the others
 * stay chosen for the next removal, those it refused with the reason. The removal then starts the
 * documents job, whose run takes the files out, and files it could not remove stay chosen with the
 * reason. Beside it, for the system's owner, Delete files (`DeleteFiles`), which takes every file
 * chosen; Remove leaves out those whose file is deleted.
 */
export const RemoveBar = ({ documents, selection }: RemoveBarProps) => {
	const queryClient = useQueryClient();
	const { can } = useMe();
	const [open, setOpen] = useState(false);
	const [counts, setCounts] = useState<RemovalCounts | null>(null);
	/** The files `counts` is of, which confirming removes: those the dry run said leave. */
	const [batch, setBatch] = useState<string[]>([]);
	/** The files the dry run refused, with the reason. */
	const [refused, setRefused] = useState<ReadonlyMap<string, string>>(() => new Map());
	const [error, setError] = useState<string | null>(null);
	const [busy, setBusy] = useState(false);
	const chosen = documents.filter((d) => selection.selected.has(d.id));
	const ids = chosen.filter(removable).map((d) => d.id);
	const names = new Map(documents.map((d) => [d.id, d.name ?? fileName(d.path)]));
	const failures = [...selection.failed].filter(([id]) => selection.selected.has(id));

	const count = async () => {
		const previewed = ids.slice(0, DOCUMENT_REMOVE_LIMIT);
		setBusy(true);
		setError(null);
		const outcome = await send(previewed, true);
		setBusy(false);
		const reasons = [...outcome.failed.values()];
		if (outcome.counts == null || outcome.removed.length === 0)
			setError(reasons[0] ?? t('documents.remove.notCounted'));
		setBatch(outcome.removed);
		setRefused(outcome.failed);
		selection.settle([], outcome.failed);
		setCounts(outcome.removed.length > 0 ? outcome.counts : null);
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
		const outcome = await send(batch, false);
		setBusy(false);
		setOpen(false);
		const failed = new Map([...refused, ...outcome.failed]);
		selection.settle(outcome.removed, failed);
		void queryClient.invalidateQueries({ queryKey: ['document-entries'] });
		void queryClient.invalidateQueries({ queryKey: ['documents'] });
		const title = t('documents.remove.leavingTitle', { count: outcome.removed.length });
		const job = jobNotice(outcome.job);
		if (failed.size > 0)
			notify.error(title, t('documents.remove.someFailed', { count: failed.size, job }));
		else if (outcome.job?.error) notify.error(title, job);
		else notify.success(title, job);
	};

	if (selection.selected.size === 0 && failures.length === 0) return null;
	const previewing = counts != null ? batch.length : Math.min(ids.length, DOCUMENT_REMOVE_LIMIT);
	return (
		<div className="space-y-1 rounded-md border border-border bg-muted/50 px-3 py-2 text-xs">
			<div className="flex flex-wrap items-center gap-2">
				<span className="text-foreground">
					{t('documents.remove.selected', { count: chosen.length })}
				</span>
				<div className="ml-auto flex items-center gap-2">
					<Button
						theme={ButtonTheme.Minimal}
						size={Size.SMALL}
						type="button"
						onClick={selection.clear}
					>
						{t('common.actions.clear')}
					</Button>
					<Button
						theme={ButtonTheme.DangerSubtle}
						size={Size.SMALL}
						type="button"
						disabled={ids.length === 0}
						onClick={start}
					>
						{t('common.actions.remove')}
					</Button>
					{can(Permission.DocumentDelete) && (
						<DeleteFiles ids={chosen.map((d) => d.id)} selection={selection} />
					)}
				</div>
			</div>
			{failures.length > 0 && (
				<ul
					aria-label={t('documents.remove.notRemoved')}
					className="space-y-0.5 text-destructive-foreground"
				>
					{failures.map(([id, reason]) => (
						<li key={id}>
							{t('documents.remove.failure', { name: names.get(id) ?? id, reason })}
						</li>
					))}
				</ul>
			)}
			<ConfirmModal
				open={open}
				title={t('documents.remove.confirmTitle', { count: previewing })}
				message={
					<>
						{ids.length > DOCUMENT_REMOVE_LIMIT && (
							<p className="mb-2">
								{t('documents.remove.firstOnly', {
									count: DOCUMENT_REMOVE_LIMIT,
									chosen: ids.length,
								})}
							</p>
						)}
						{counts != null && refused.size > 0 && (
							<p className="mb-2">
								{t('documents.remove.refusedStay', { count: refused.size })}
							</p>
						)}
						{counts != null ? (
							<RemovalSummary counts={counts} />
						) : busy ? (
							t('documents.remove.counting')
						) : null}
					</>
				}
				confirmLabel={
					counts == null ? t('documents.remove.countAgain') : t('common.actions.remove')
				}
				confirming={busy}
				error={error}
				onConfirm={remove}
				onCancel={() => setOpen(false)}
				className="w-full max-w-md"
			/>
		</div>
	);
};
