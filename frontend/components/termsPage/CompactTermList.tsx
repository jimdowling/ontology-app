// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useRef, useState } from 'react';

import { BULK_LIMIT, termsApi } from '@/api/terms';
import { Button } from '@/common/Button';
import { CertificationBadge } from '@/common/CertificationBadge';
import { CHECKBOX_CLASS } from '@/common/fieldClasses';
import { ConfirmModal } from '@/common/modal/ConfirmModal';
import { notify } from '@/common/notifier';
import { ButtonTheme, Size } from '@/enums/button';
import { BulkAction, TermSource } from '@/enums/terms';
import { t } from '@/lib/i18n';
import type { Term } from '@/types/terms';

/** The Terms chosen, and why each one a bulk action left alone was not changed. */
export type TermSelection = { ids: ReadonlySet<string>; failed: ReadonlyMap<string, string> };

export const NO_SELECTION: TermSelection = { ids: new Set(), failed: new Map() };

type CompactTermListProps = {
	terms: Term[];
	/** Whether the caller may certify and remove: shows the checkboxes and the bar. */
	canEdit: boolean;
	onOpen: (term: Term) => void;
	/** Held by the caller, so that it outlives the list read again after a bulk action. */
	selection: TermSelection;
	onSelect: (next: TermSelection) => void;
	/** After a bulk action changed Terms, so the list is read again. */
	onChanged: () => void;
};

const fromDocument = (term: Term) => term.source === TermSource.Document;

const origin = (term: Term): string => {
	if (!fromDocument(term)) return t('terms.compact.fromData');
	return term.source_lost ? t('terms.compact.documentGone') : t('terms.compact.fromDocument');
};

type Outcome = {
	done: string[];
	/** Each id not changed, with the reason. */
	failed: Map<string, string>;
};

/**
 * Sends the ids `BULK_LIMIT` at a time, stopping at the first failure, which
 * every id not yet sent fails with.
 */
const sendInBatches = async (action: BulkAction, ids: string[]): Promise<Outcome> => {
	const outcome: Outcome = { done: [], failed: new Map() };
	for (let start = 0; start < ids.length; start += BULK_LIMIT) {
		const res = await termsApi.bulk(action, ids.slice(start, start + BULK_LIMIT));
		if (res.error || res.data == null) {
			const reason = res.message ?? t('terms.bulk.notChanged');
			for (const id of ids.slice(start)) outcome.failed.set(id, reason);
			break;
		}
		outcome.done.push(...res.data.done);
		for (const { id, reason } of res.data.skipped) outcome.failed.set(id, reason);
	}
	return outcome;
};

/** One row per Term, with a checkbox for certifying or removing many at once. */
export const CompactTermList = ({
	terms,
	canEdit,
	onOpen,
	selection,
	onSelect,
	onChanged,
}: CompactTermListProps) => {
	const [running, setRunning] = useState<BulkAction | null>(null);
	const [confirmingRemove, setConfirmingRemove] = useState(false);
	const headerRef = useRef<HTMLInputElement>(null);
	const selected = selection.ids;

	const chosen = terms.filter((term) => selected.has(term.id));
	const allChosen = terms.length > 0 && chosen.length === terms.length;
	const documentCount = chosen.filter(fromDocument).length;

	useEffect(() => {
		if (headerRef.current != null) {
			headerRef.current.indeterminate = chosen.length > 0 && !allChosen;
		}
	}, [chosen.length, allChosen]);

	const choose = (termId: string, on: boolean) => {
		const next = new Set(selected);
		if (on) next.add(termId);
		else next.delete(termId);
		onSelect({ ...selection, ids: next });
	};

	const run = async (action: BulkAction) => {
		setRunning(action);
		const outcome = await sendInBatches(
			action,
			chosen.map((term) => term.id),
		);
		setRunning(null);
		setConfirmingRemove(false);
		const done = new Set(outcome.done);
		onSelect({
			ids: new Set([...selected].filter((id) => !done.has(id))),
			failed: outcome.failed,
		});
		if (outcome.done.length > 0) onChanged();
		const certify = action === BulkAction.Certify;
		const title = certify
			? t('terms.bulk.certified', { count: outcome.done.length })
			: t('terms.bulk.removed', { count: outcome.done.length });
		if (outcome.failed.size > 0)
			notify.error(
				title,
				certify
					? t('terms.bulk.notCertified', { count: outcome.failed.size })
					: t('terms.bulk.notRemoved', { count: outcome.failed.size }),
			);
		else notify.success(title);
	};

	return (
		<div className="rounded-lg border border-border bg-card">
			{canEdit && (
				<div className="flex min-h-11 flex-wrap items-center gap-3 border-b border-border px-3 py-2 text-sm">
					<input
						ref={headerRef}
						type="checkbox"
						className={CHECKBOX_CLASS}
						aria-label={t('terms.compact.selectAll')}
						checked={allChosen}
						onChange={(event) =>
							onSelect({
								...selection,
								ids: event.target.checked
									? new Set(terms.map((term) => term.id))
									: new Set(),
							})
						}
					/>
					<span className="text-muted-foreground">
						{chosen.length > 0
							? t('terms.compact.selected', { count: chosen.length })
							: t('terms.compact.loaded', { count: terms.length })}
					</span>
					{chosen.length > 0 && (
						<div className="ml-auto flex items-center gap-2">
							<Button
								theme={ButtonTheme.Primary}
								size={Size.SMALL}
								type="button"
								loading={running === BulkAction.Certify}
								disabled={running != null}
								onClick={() => void run(BulkAction.Certify)}
							>
								{t('terms.compact.certify')}
							</Button>
							<Button
								theme={ButtonTheme.DangerSubtle}
								size={Size.SMALL}
								type="button"
								disabled={running != null}
								onClick={() => setConfirmingRemove(true)}
							>
								{t('common.actions.remove')}
							</Button>
						</div>
					)}
				</div>
			)}
			<ul aria-label={t('terms.compact.listLabel')}>
				{terms.map((term) => {
					const reason = selection.failed.get(term.id);
					return (
						<li
							key={term.id}
							className="border-b border-border px-3 py-2 text-sm last:border-b-0"
						>
							<div className="flex items-center gap-3">
								{canEdit && (
									<input
										type="checkbox"
										className={CHECKBOX_CLASS}
										aria-label={t('terms.compact.selectNamed', {
											name: term.name,
										})}
										checked={selected.has(term.id)}
										onChange={(event) => choose(term.id, event.target.checked)}
									/>
								)}
								<button
									type="button"
									className="max-w-[40%] shrink-0 truncate text-left font-medium text-foreground hover:underline"
									onClick={() => onOpen(term)}
								>
									{term.name}
								</button>
								<span className="min-w-0 flex-1 truncate text-muted-foreground">
									{term.synonyms?.join(', ')}
								</span>
								<span className="shrink-0 text-xs text-muted-foreground">
									{origin(term)}
								</span>
								<CertificationBadge status={term.certification} />
							</div>
							{reason != null && (
								<p className="mt-1 text-xs text-destructive-foreground">{reason}</p>
							)}
						</li>
					);
				})}
			</ul>
			<ConfirmModal
				open={confirmingRemove}
				title={t('terms.compact.removeTitle', { count: chosen.length })}
				message={
					<>
						{documentCount > 0 &&
							t('terms.compact.removeDocuments', { count: documentCount })}
						{documentCount > 0 && ' '}
						{chosen.length - documentCount > 0 &&
							t('terms.compact.removeData', { count: chosen.length - documentCount })}
					</>
				}
				confirmLabel={t('common.actions.remove')}
				confirming={running === BulkAction.Remove}
				onConfirm={() => run(BulkAction.Remove)}
				onCancel={() => setConfirmingRemove(false)}
			/>
		</div>
	);
};
