// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useMemo, useState } from 'react';
import { metricDrafts } from '@/api/metricDrafts';
import { Button, CopyButton } from '@/common/Button';
import { Size } from '@/enums/button';
import { parseSqlResponse } from '@/lib/parseSqlResponse';
import type { MetricDraft, MetricDraftState, SemanticAnswer } from '@/types/semanticQuery';
import { DynamicTable } from './DynamicTable';
import { FormattedContent } from './FormattedContent';
import { SemanticQuerySection } from './SemanticQuerySection';

const STATES: Record<MetricDraftState, string> = {
	pending_confirmation: 'Waiting for your confirmation',
	confirming: 'Being added to the semantic layer',
	completed: 'Added to the semantic layer',
	pending_promotion: 'Valid, waiting for a Data owner to promote its build',
	failed: 'Not added',
};

type DraftMetricCardProps = {
	draft: MetricDraft;
	className?: string;
};

/**
 * A metric chat drafted for a question no metric answered: its definition in
 * words and as YAML, a confirm action while it waits for its asker, then
 * where it stands and, once served, the question's answer.
 */
export const DraftMetricCard = ({ draft: offered, className }: DraftMetricCardProps) => {
	const [draft, setDraft] = useState(offered);
	const [answer, setAnswer] = useState<SemanticAnswer | null>(null);
	const [confirming, setConfirming] = useState(false);
	const [problem, setProblem] = useState<string | null>(null);

	// A turn read back from history shows the draft as it was offered; ask
	// where its confirmation stands now.
	useEffect(() => {
		if (offered.state !== 'pending_confirmation' && offered.state !== 'confirming') return;
		let current = true;
		void metricDrafts.get(offered.id).then((response) => {
			if (current && !response.error && response.data) setDraft(response.data.draft);
		});
		return () => {
			current = false;
		};
	}, [offered.id, offered.state]);

	const confirm = async () => {
		setConfirming(true);
		setProblem(null);
		const response = await metricDrafts.confirm(draft.id, draft.hash);
		setConfirming(false);
		if (response.error || !response.data) {
			setProblem(response.message ?? 'The drafted metric could not be confirmed.');
			return;
		}
		setDraft(response.data.draft);
		setAnswer(response.data.answer);
	};

	const table = useMemo(
		() => parseSqlResponse(answer?.sql_response_from_db?.[0] ?? null),
		[answer],
	);
	const failed = draft.state === 'failed';

	return (
		<section
			aria-label="Drafted metric"
			className={`rounded-lg border border-zinc-200 bg-white p-3 dark:border-zinc-700 dark:bg-zinc-900 ${className ?? ''}`}
		>
			<div className="flex flex-wrap items-center justify-between gap-2">
				<span className="text-xs font-medium text-secondary dark:text-zinc-400">
					Drafted metric:{' '}
					<span className="text-heading dark:text-zinc-100">{draft.label}</span>
				</span>
				<span
					role="status"
					className={`text-xs font-medium ${failed ? 'text-red-600 dark:text-red-400' : 'text-accent-strong dark:text-accent-soft'}`}
				>
					{STATES[draft.state] ?? draft.state}
				</span>
			</div>
			<p className="mt-2 text-sm text-body dark:text-zinc-200">{draft.words}</p>
			<div className="group relative mt-2 overflow-hidden rounded-lg bg-zinc-900 dark:bg-zinc-950">
				<div className="flex items-center justify-between border-b border-zinc-700 px-3 py-1.5">
					<span className="text-xs font-medium text-zinc-400">
						models/drafted/{draft.name}.yml
					</span>
					<CopyButton text={draft.definition} />
				</div>
				<pre className="p-3 text-xs leading-relaxed whitespace-pre-wrap text-zinc-100">
					<code>{draft.definition}</code>
				</pre>
			</div>
			{draft.message && (
				<p
					className={`mt-2 text-xs wrap-anywhere ${failed ? 'text-red-600 dark:text-red-400' : 'text-secondary dark:text-zinc-400'}`}
				>
					{draft.message}
				</p>
			)}
			{problem && (
				<p role="alert" className="mt-2 text-xs text-red-600 dark:text-red-400">
					{problem}
				</p>
			)}
			{draft.state === 'pending_confirmation' && (
				<div className="mt-3">
					<Button size={Size.SMALL} loading={confirming} onClick={confirm}>
						Confirm and add to the semantic layer
					</Button>
				</div>
			)}
			{answer?.error && (
				<p role="alert" className="mt-2 text-xs text-red-600 dark:text-red-400">
					{answer.error}
				</p>
			)}
			{answer?.response && (
				<FormattedContent
					content={answer.response}
					className="mt-3 text-sm leading-relaxed"
				/>
			)}
			{table && (
				<div className="mt-2">
					<DynamicTable table={table} />
				</div>
			)}
			{answer?.semantic_query && (
				<SemanticQuerySection
					query={answer.semantic_query}
					sql={answer.sql_code ?? undefined}
					className="mt-3"
				/>
			)}
		</section>
	);
};
