// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useRef, useState } from 'react';

import { ANALYSIS_BULK_LIMIT, analyses } from '@/api/analyses';
import { Button } from '@/common/Button';
import { CHECKBOX_CLASS } from '@/common/fieldClasses';
import { ConfirmModal } from '@/common/modal/ConfirmModal';
import { notify } from '@/common/notifier';
import { AnalysisBulkAction, type SuggestionPublication } from '@/enums/analysis';
import { ButtonTheme, Size } from '@/enums/button';
import { t } from '@/lib/i18n';
import type { CustomAnalysis } from '@/types/analysis';
import { PUBLICATION_MESSAGE, SuggestionBadge, SuggestionQuery } from './SuggestionDetails';

type CompactAnalysisListProps = {
	analyses: CustomAnalysis[];
	/** Whether the caller may certify and reject: shows the checkboxes and the bar. */
	canManage: boolean;
	/** The question the address names, marked. */
	focusId: string | null;
	/** After a bulk action, with the questions it decided as they now stand. */
	onDecided: (action: AnalysisBulkAction, decided: CustomAnalysis[]) => void;
};

type Outcome = {
	done: CustomAnalysis[];
	/** Each id not decided, with the reason. */
	failed: Map<string, string>;
	publication: SuggestionPublication | null;
};

/**
 * Sends the ids `ANALYSIS_BULK_LIMIT` at a time, stopping at the first
 * failure, which every id not yet decided fails with. The first batch that
 * changed anything started the publication, which covers the later ones.
 */
const sendInBatches = async (action: AnalysisBulkAction, ids: string[]): Promise<Outcome> => {
	const outcome: Outcome = { done: [], failed: new Map(), publication: null };
	for (let start = 0; start < ids.length; start += ANALYSIS_BULK_LIMIT) {
		const res = await analyses.bulk(action, ids.slice(start, start + ANALYSIS_BULK_LIMIT));
		if (res.error || res.data == null) {
			const reason = res.message ?? t('analysis.bulk.notChanged');
			for (const id of ids.slice(start)) outcome.failed.set(id, reason);
			break;
		}
		outcome.done.push(...res.data.done);
		for (const { id, reason } of res.data.skipped) outcome.failed.set(id, reason);
		outcome.publication ??= res.data.publication;
	}
	return outcome;
};

/** One row per suggested question, with a checkbox for certifying or rejecting many at once. */
export const CompactAnalysisList = ({
	analyses: rows,
	canManage,
	focusId,
	onDecided,
}: CompactAnalysisListProps) => {
	const [selected, setSelected] = useState<Set<string>>(() => new Set());
	const [failed, setFailed] = useState<Map<string, string>>(() => new Map());
	const [opened, setOpened] = useState<Set<string>>(() => new Set());
	const [running, setRunning] = useState<AnalysisBulkAction | null>(null);
	const [confirmingReject, setConfirmingReject] = useState(false);
	const headerRef = useRef<HTMLInputElement>(null);

	const chosen = rows.filter((row) => selected.has(row.id));
	const allChosen = rows.length > 0 && chosen.length === rows.length;

	useEffect(() => {
		if (headerRef.current != null) {
			headerRef.current.indeterminate = chosen.length > 0 && !allChosen;
		}
	}, [chosen.length, allChosen]);

	const toggle = (held: Set<string>, id: string, on: boolean) => {
		const next = new Set(held);
		if (on) next.add(id);
		else next.delete(id);
		return next;
	};

	const run = async (action: AnalysisBulkAction) => {
		setRunning(action);
		const outcome = await sendInBatches(
			action,
			chosen.map((row) => row.id),
		);
		setRunning(null);
		setConfirmingReject(false);
		setFailed(outcome.failed);
		setSelected(new Set(outcome.failed.keys()));
		if (outcome.done.length > 0) onDecided(action, outcome.done);
		const certify = action === AnalysisBulkAction.Certify;
		const title = certify
			? t('analysis.bulk.certified', { count: outcome.done.length })
			: t('analysis.bulk.rejected', { count: outcome.done.length });
		const message = [
			outcome.failed.size > 0
				? certify
					? t('analysis.bulk.notCertified', { count: outcome.failed.size })
					: t('analysis.bulk.notRejected', { count: outcome.failed.size })
				: '',
			outcome.publication != null ? PUBLICATION_MESSAGE[outcome.publication] : '',
		]
			.filter(Boolean)
			.join(' ');
		if (outcome.failed.size > 0) notify.error(title, message);
		else notify.success(title, message);
	};

	return (
		<div className="rounded-lg border border-border bg-card">
			{canManage && (
				<div className="flex min-h-11 flex-wrap items-center gap-3 border-b border-border px-3 py-2 text-sm">
					<input
						ref={headerRef}
						type="checkbox"
						className={CHECKBOX_CLASS}
						aria-label={t('analysis.compact.selectAll')}
						checked={allChosen}
						onChange={(event) =>
							setSelected(
								event.target.checked
									? new Set(rows.map((row) => row.id))
									: new Set(),
							)
						}
					/>
					<span className="text-muted-foreground">
						{chosen.length > 0
							? t('analysis.compact.selected', { count: chosen.length })
							: t('analysis.compact.loaded', { count: rows.length })}
					</span>
					{chosen.length > 0 && (
						<div className="ml-auto flex items-center gap-2">
							<Button
								theme={ButtonTheme.Primary}
								size={Size.SMALL}
								type="button"
								loading={running === AnalysisBulkAction.Certify}
								disabled={running != null}
								onClick={() => void run(AnalysisBulkAction.Certify)}
							>
								{t('analysis.actions.certify')}
							</Button>
							<Button
								theme={ButtonTheme.DangerSubtle}
								size={Size.SMALL}
								type="button"
								disabled={running != null}
								onClick={() => setConfirmingReject(true)}
							>
								{t('analysis.actions.reject')}
							</Button>
						</div>
					)}
				</div>
			)}
			<ul aria-label={t('analysis.compact.listLabel')}>
				{rows.map((row) => {
					const open = opened.has(row.id);
					const focused = row.id === focusId;
					const reason = failed.get(row.id);
					return (
						<li
							key={row.id}
							id={`analysis-${row.id}`}
							aria-current={focused ? 'true' : undefined}
							className={`border-b border-border px-3 py-2 text-sm last:border-b-0 ${
								focused ? 'bg-muted ring-2 ring-primary/30 ring-inset' : ''
							}`}
						>
							<div className="flex min-h-7 items-center gap-3">
								{canManage && (
									<input
										type="checkbox"
										className={CHECKBOX_CLASS}
										aria-label={t('analysis.compact.selectNamed', {
											name: row.name,
										})}
										checked={selected.has(row.id)}
										onChange={(event) =>
											setSelected((held) =>
												toggle(held, row.id, event.target.checked),
											)
										}
									/>
								)}
								<button
									type="button"
									aria-expanded={open}
									className="max-w-[40%] shrink-0 truncate text-left font-medium text-foreground hover:underline"
									onClick={() => setOpened((held) => toggle(held, row.id, !open))}
								>
									{row.name}
								</button>
								<span className="min-w-0 flex-1 truncate text-muted-foreground">
									{row.description}
								</span>
								{row.structured_query != null && (
									<span className="shrink-0 text-xs text-muted-foreground">
										{row.structured_query.database}
									</span>
								)}
								<SuggestionBadge state={row.state} />
							</div>
							{reason != null && (
								<p className="mt-1 text-xs text-destructive-foreground">{reason}</p>
							)}
							{open && (
								<div className="mt-2 space-y-2">
									{row.description != null && row.description.trim() !== '' && (
										<p className="text-sm text-foreground">{row.description}</p>
									)}
									{row.structured_query != null && (
										<SuggestionQuery query={row.structured_query} />
									)}
								</div>
							)}
						</li>
					);
				})}
			</ul>
			<ConfirmModal
				open={confirmingReject}
				title={t('analysis.compact.rejectTitle', { count: chosen.length })}
				message={t('analysis.compact.rejectMessage')}
				confirmLabel={t('analysis.actions.reject')}
				confirming={running === AnalysisBulkAction.Reject}
				onConfirm={() => run(AnalysisBulkAction.Reject)}
				onCancel={() => setConfirmingReject(false)}
			/>
		</div>
	);
};
