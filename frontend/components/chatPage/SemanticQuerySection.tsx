// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { SqlBlock } from '@/common/SqlBlock';
import type { SemanticQuery, SemanticRequest } from '@/types/semanticQuery';

const KINDS: Record<string, string> = {
	metric_query: 'Metric query',
	listing: 'Listing',
	draft: 'No metric fits: a metric was drafted',
	no_metric_fits: 'No metric fits',
	no_dimension: 'No dimension or join for this',
	information: 'Answered from the ontology',
	refused: 'No query the semantic layer accepts',
};

const valueText = (value: unknown): string =>
	typeof value === 'string' ? `'${value}'` : JSON.stringify(value);

const orderText = (name: string): string =>
	name.startsWith('-') ? `${name.slice(1)} descending` : name;

const requestRows = (request: SemanticRequest): [string, string][] => {
	const rows: [string, string][] = [];
	const listing = request.metrics.length === 0;
	if (!listing) rows.push(['Metrics', request.metrics.join(', ')]);
	if (request.group_by.length > 0) {
		const how = request.apply_group_by ? 'each distinct value' : 'every row';
		rows.push(
			listing
				? ['Listing', `${request.group_by.join(', ')} (${how})`]
				: ['Grouped by', request.group_by.join(', ')],
		);
	}
	const filters = [
		...request.filters.map((f) => `${f.group_by} ${f.op} ${valueText(f.value)}`),
		...request.where,
	];
	if (filters.length > 0) rows.push(['Filters', filters.join('; ')]);
	if (request.having.length > 0) {
		rows.push([
			'Having',
			request.having.map((h) => `${h.metric} ${h.op} ${valueText(h.value)}`).join('; '),
		]);
	}
	if (request.time_range) {
		const { start, end } = request.time_range;
		rows.push(['Time range', `${start ?? 'any start'} to ${end ?? 'any end'}`]);
	}
	if (request.order_by.length > 0) {
		rows.push(['Order', request.order_by.map(orderText).join(', ')]);
	}
	if (request.limit != null) rows.push(['Limit', String(request.limit)]);
	return rows;
};

const runRows = (query: SemanticQuery): [string, string][] => {
	const rows: [string, string][] = [];
	const where = [query.project, query.build != null ? `build ${query.build}` : null]
		.filter(Boolean)
		.join(', ');
	rows.push(['Semantic project', where]);
	if (query.rows != null) {
		const kept = query.cut ? `, the first 1000 kept` : '';
		rows.push(['Rows', `${query.rows}${kept}`]);
	}
	const notes = [
		query.truncated ? 'cut at the gateway’s row cap' : null,
		query.cache ? `cache ${query.cache}` : null,
		query.served_from ? `read from ${query.served_from}` : null,
		query.stale ? 'the build is older than the newest compile' : null,
	].filter(Boolean);
	if (notes.length > 0) rows.push(['Run', notes.join(', ')]);
	if (query.missing) rows.push(['To be added', query.missing]);
	return rows;
};

type SemanticQuerySectionProps = {
	query: SemanticQuery;
	/** The SQL the gateway planned; the query's own when not given. */
	sql?: string;
	className?: string;
};

/** What an answer asked of the semantic layer, and the SQL the gateway planned for it. */
export const SemanticQuerySection = ({ query, sql, className }: SemanticQuerySectionProps) => {
	const planned = sql || query.sql || undefined;
	const rows = [...(query.request ? requestRows(query.request) : []), ...runRows(query)];
	const kind = query.kind ? (KINDS[query.kind] ?? query.kind) : 'Saved query';
	return (
		<section aria-label="Semantic query" className={className}>
			<div className="mb-1 text-xs font-medium text-secondary dark:text-zinc-400">
				Semantic query · {kind}
			</div>
			{query.explanation && (
				<p className="mb-1 text-xs text-body dark:text-zinc-300">{query.explanation}</p>
			)}
			<dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 text-xs">
				{rows.map(([term, text]) => (
					<div key={term} className="contents">
						<dt className="text-secondary dark:text-zinc-400">{term}</dt>
						<dd className="wrap-anywhere text-heading dark:text-zinc-100">{text}</dd>
					</div>
				))}
			</dl>
			{planned && <SqlBlock sql={planned} label="Planned SQL" className="mt-2" />}
		</section>
	);
};
