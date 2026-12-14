// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';

import { DOCUMENT_REMOVE_LIMIT, documentsApi } from '@/api/documents';
import { Button } from '@/common/Button';
import { CHECKBOX_CLASS } from '@/common/fieldClasses';
import { ConfirmModal } from '@/common/modal/ConfirmModal';
import { notify } from '@/common/notifier';
import type { DocumentSelection } from '@/components/documents/RemoveDocuments';
import { ButtonTheme, Size } from '@/enums/button';
import { Extracted } from '@/enums/documents';
import { jobErrorTitle, kindCountsLabel } from '@/lib/documents';
import { t, type TextKey } from '@/lib/i18n';
import type { DocumentsJob, RemovalCounts } from '@/types/documents';

const EXTRACTED_LABEL: Record<Extracted, TextKey> = {
	[Extracted.Passages]: 'documents.delete.passages',
	[Extracted.Statements]: 'documents.delete.statements',
};

const KEPT_LABEL: Record<Extracted, TextKey> = {
	[Extracted.Passages]: 'documents.delete.keptPassages',
	[Extracted.Statements]: 'documents.delete.keptStatements',
};

/** What stays of a deleted file, as `its passages in the search index and what it states in the ontology`. */
export const keptLabel = (kept: readonly Extracted[]): string => {
	const [first, second] = kept.map((part) => t(KEPT_LABEL[part]));
	return second == null
		? (first ?? '')
		: t('documents.delete.keptList', { first: first ?? '', second });
};

type Outcome = {
	counts: RemovalCounts | null;
	deleted: string[];
	/** Each id not deleted, with the reason. */
	failed: Map<string, string>;
	job: DocumentsJob | null;
};

/** Sends `ids`, at most `DOCUMENT_REMOVE_LIMIT`, in one request; when it fails, each id fails with its reason. */
const send = async (ids: string[], extracted: Extracted[], dryRun: boolean): Promise<Outcome> => {
	const outcome: Outcome = { counts: null, deleted: [], failed: new Map(), job: null };
	const res = await documentsApi.deleteFiles(ids, extracted, dryRun);
	if (res.error || res.data == null) {
		const reason = res.message ?? t('documents.delete.failed');
		for (const id of ids) outcome.failed.set(id, reason);
		return outcome;
	}
	outcome.counts = res.data.counts;
	outcome.job = res.job ?? null;
	for (const file of res.data.files) {
		if (file.deletes && file.id != null) outcome.deleted.push(file.id);
		else
			outcome.failed.set(
				file.id ?? file.asked,
				file.reason ?? t('documents.delete.fileNotDeleted'),
			);
	}
	return outcome;
};

/** What the deletion says of the documents job: started, a run under way, or why it did not start. */
const jobNotice = (job: DocumentsJob | null): string => {
	if (job == null) return '';
	if (job.error)
		return t('documents.job.errorDetail', { title: jobErrorTitle(job), error: job.error });
	if (job.started) return t('documents.delete.jobStarted');
	if (job.running) return t('documents.delete.runUnderWay');
	return t('documents.job.notStarted');
};

type DeletionSummaryProps = {
	counts: RemovalCounts;
	extracted: readonly Extracted[];
};

/** What the dry run said goes: the files, and of what was ticked, the passages and the statements, with those that stay. */
export const DeletionSummary = ({ counts, extracted }: DeletionSummaryProps) => (
	<div className="space-y-2" aria-label={t('documents.delete.whatGoes')}>
		<p>{t('documents.delete.filesGo', { count: counts.files })}</p>
		{extracted.includes(Extracted.Passages) && (
			<p>{t('documents.delete.passagesGo', { count: counts.passages })}</p>
		)}
		{extracted.includes(Extracted.Statements) && (
			<>
				<p>
					{counts.statements > 0
						? t('documents.delete.statementsGoByKind', {
								statements: t('documents.count.statements', {
									count: counts.statements,
								}),
								kinds: kindCountsLabel(counts.removed),
							})
						: t('documents.delete.statementsGo', {
								statements: t('documents.count.statements', {
									count: counts.statements,
								}),
							})}
				</p>
				{counts.certified > 0 && (
					<p>{t('documents.remove.staying', { count: counts.certified })}</p>
				)}
				{counts.shared > 0 && (
					<p>{t('documents.remove.shared', { count: counts.shared })}</p>
				)}
				{counts.kept > 0 && <p>{t('documents.remove.kept', { count: counts.kept })}</p>}
			</>
		)}
		{extracted.length < Object.values(Extracted).length && (
			<p>{t('documents.delete.staysNote')}</p>
		)}
	</div>
);

type DeleteFilesProps = {
	/** The documents chosen, in the list's order. */
	ids: string[];
	selection: DocumentSelection;
};

/**
 * Delete files, for the system's owner: asks which of what was extracted from the first
 * `DOCUMENT_REMOVE_LIMIT` files chosen goes with them, nothing unless ticked, counts it with a dry
 * run at each change, and asks to confirm deleting exactly the files the dry run said delete. The
 * deletion then starts the documents job, whose run deletes the files; those it refused stay
 * chosen with the reason.
 */
export const DeleteFiles = ({ ids, selection }: DeleteFilesProps) => {
	const queryClient = useQueryClient();
	const [open, setOpen] = useState(false);
	const [extracted, setExtracted] = useState<Extracted[]>([]);
	const [counts, setCounts] = useState<RemovalCounts | null>(null);
	/** The files `counts` is of, which confirming deletes: those the dry run said delete. */
	const [batch, setBatch] = useState<string[]>([]);
	/** The files the dry run refused, with the reason. */
	const [refused, setRefused] = useState<ReadonlyMap<string, string>>(() => new Map());
	const [error, setError] = useState<string | null>(null);
	const [busy, setBusy] = useState(false);
	/** The dry run asked for last: an answer to an earlier one is of other ticks, and dropped. */
	const asked = useRef(0);

	const count = async (parts: Extracted[]) => {
		const mine = ++asked.current;
		setBusy(true);
		setError(null);
		setCounts(null);
		const outcome = await send(ids.slice(0, DOCUMENT_REMOVE_LIMIT), parts, true);
		if (mine !== asked.current) return;
		setBusy(false);
		const reasons = [...outcome.failed.values()];
		if (outcome.counts == null || outcome.deleted.length === 0)
			setError(reasons[0] ?? t('documents.delete.notCounted'));
		setBatch(outcome.deleted);
		setRefused(outcome.failed);
		selection.settle([], outcome.failed);
		setCounts(outcome.deleted.length > 0 ? outcome.counts : null);
	};

	const start = () => {
		setOpen(true);
		setExtracted([]);
		void count([]);
	};

	const tick = (part: Extracted, on: boolean) => {
		const next = Object.values(Extracted).filter((other) =>
			other === part ? on : extracted.includes(other),
		);
		setExtracted(next);
		void count(next);
	};

	const confirm = async () => {
		if (counts == null) {
			await count(extracted);
			return;
		}
		setBusy(true);
		const outcome = await send(batch, extracted, false);
		setBusy(false);
		setOpen(false);
		const failed = new Map([...refused, ...outcome.failed]);
		selection.settle(outcome.deleted, failed);
		void queryClient.invalidateQueries({ queryKey: ['document-entries'] });
		void queryClient.invalidateQueries({ queryKey: ['documents'] });
		const title = t('documents.delete.deletingTitle', { count: outcome.deleted.length });
		const job = jobNotice(outcome.job);
		if (failed.size > 0)
			notify.error(title, t('documents.delete.someFailed', { count: failed.size, job }));
		else if (outcome.job?.error) notify.error(title, job);
		else notify.success(title, job);
	};

	const previewing = counts != null ? batch.length : Math.min(ids.length, DOCUMENT_REMOVE_LIMIT);
	return (
		<>
			<Button
				theme={ButtonTheme.DangerSubtle}
				size={Size.SMALL}
				type="button"
				disabled={ids.length === 0}
				onClick={start}
			>
				{t('documents.delete.action')}
			</Button>
			<ConfirmModal
				open={open}
				title={t('documents.delete.confirmTitle', { count: previewing })}
				message={
					<>
						{ids.length > DOCUMENT_REMOVE_LIMIT && (
							<p className="mb-2">
								{t('documents.delete.firstOnly', {
									count: DOCUMENT_REMOVE_LIMIT,
									chosen: ids.length,
								})}
							</p>
						)}
						{counts != null && refused.size > 0 && (
							<p className="mb-2">
								{t('documents.delete.refusedStay', { count: refused.size })}
							</p>
						)}
						<fieldset className="mb-3 space-y-1">
							<legend className="mb-1 text-foreground">
								{t('documents.delete.alsoDelete')}
							</legend>
							{Object.values(Extracted).map((part) => (
								<label key={part} className="flex items-center gap-2">
									<input
										type="checkbox"
										className={CHECKBOX_CLASS}
										checked={extracted.includes(part)}
										onChange={(event) => tick(part, event.target.checked)}
									/>
									{t(EXTRACTED_LABEL[part])}
								</label>
							))}
						</fieldset>
						{counts != null ? (
							<DeletionSummary counts={counts} extracted={extracted} />
						) : busy ? (
							t('documents.delete.counting')
						) : null}
					</>
				}
				confirmLabel={
					counts == null ? t('documents.remove.countAgain') : t('documents.delete.action')
				}
				confirming={busy}
				error={error}
				onConfirm={confirm}
				onCancel={() => setOpen(false)}
				className="w-full max-w-md"
			/>
		</>
	);
};
