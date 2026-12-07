// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { Icon, IconName } from '@/common/icons';
import { t, type TextKey } from '@/lib/i18n';
import type { ExplorationGraph } from '@/types/exploration';
import { nodeKind, TermSource, termSource } from './documentViews';
import {
	DOCUMENT_SOURCE_MARKER_COLOR,
	NODE_TYPE_ACCENT_COLOR,
	nodeTint,
	type NodeType,
} from './graph/nodeTypeColors';

/** Each kind's legend entry, a label and its `{count}`. */
const KINDS: { kind: NodeType; icon: IconName; labelKey: TextKey }[] = [
	{ kind: 'term', icon: IconName.Terms, labelKey: 'exploration.legend.terms' },
	{ kind: 'role', icon: IconName.User, labelKey: 'exploration.legend.roles' },
	{ kind: 'system', icon: IconName.Connection, labelKey: 'exploration.legend.systems' },
	{
		kind: 'businessRule',
		icon: IconName.Lightning,
		labelKey: 'exploration.legend.businessRules',
	},
	{ kind: 'document', icon: IconName.Copy, labelKey: 'exploration.legend.documents' },
	{ kind: 'table', icon: IconName.Table, labelKey: 'exploration.legend.tables' },
	{ kind: 'column', icon: IconName.Column, labelKey: 'exploration.legend.columns' },
	{ kind: 'schema', icon: IconName.Schema, labelKey: 'exploration.legend.schemas' },
];

const SOURCES: { source: TermSource; labelKey: TextKey }[] = [
	{ source: TermSource.Glossary, labelKey: 'exploration.legend.glossaryTerms' },
	{ source: TermSource.Data, labelKey: 'exploration.legend.termsFromData' },
];

const toggled = <T,>(set: ReadonlySet<T>, value: T): Set<T> => {
	const next = new Set(set);
	if (!next.delete(value)) next.add(value);
	return next;
};

const ROW =
	'flex items-center gap-1.5 rounded px-1 text-xs font-medium text-foreground transition-opacity hover:bg-muted';

type DocumentLegendProps = {
	graph: ExplorationGraph;
	hiddenKinds: ReadonlySet<NodeType>;
	hiddenSources: ReadonlySet<TermSource>;
	showCites: boolean;
	onHiddenKindsChange: (kinds: ReadonlySet<NodeType>) => void;
	onHiddenSourcesChange: (sources: ReadonlySet<TermSource>) => void;
	onShowCitesChange: (show: boolean) => void;
};

/**
 * The Semantic layer's legend once documents are drawn into it: each kind
 * of node, and the glossary's Terms apart from those that only stand for a
 * table, with its count, filters the canvas when clicked; citations of
 * documents are drawn on request.
 */
export const DocumentLegend = ({
	graph,
	hiddenKinds,
	hiddenSources,
	showCites,
	onHiddenKindsChange,
	onHiddenSourcesChange,
	onShowCitesChange,
}: DocumentLegendProps) => {
	const kinds = new Map<NodeType, number>();
	const sources = new Map<TermSource, number>();
	graph.nodes.forEach((node) => {
		kinds.set(nodeKind(node), (kinds.get(nodeKind(node)) ?? 0) + 1);
		const source = termSource(node);
		if (source != null) sources.set(source, (sources.get(source) ?? 0) + 1);
	});
	return (
		<div className="flex flex-col gap-2">
			<div
				role="group"
				aria-label={t('exploration.legend.nodeTypes')}
				className="grid grid-cols-2 gap-x-3 gap-y-1"
			>
				{KINDS.filter(({ kind }) => kinds.has(kind)).map(({ kind, icon, labelKey }) => {
					const color = NODE_TYPE_ACCENT_COLOR[kind];
					const hidden = hiddenKinds.has(kind);
					return (
						<button
							key={kind}
							type="button"
							aria-pressed={!hidden}
							onClick={() => onHiddenKindsChange(toggled(hiddenKinds, kind))}
							className={`${ROW} ${hidden ? 'opacity-40' : ''}`}
						>
							<span
								className="h-3 w-3 rounded-full border"
								style={{ borderColor: color, backgroundColor: nodeTint(color) }}
							/>
							<Icon name={icon} className="h-4 w-4" style={{ color }} />
							{t(labelKey, { count: kinds.get(kind) ?? 0 })}
						</button>
					);
				})}
			</div>
			<div
				role="group"
				aria-label={t('exploration.legend.termSources')}
				className="flex flex-col gap-1"
			>
				{SOURCES.filter(({ source }) => sources.has(source)).map(({ source, labelKey }) => {
					const hidden = hiddenSources.has(source);
					const term = NODE_TYPE_ACCENT_COLOR.term;
					return (
						<button
							key={source}
							type="button"
							aria-pressed={!hidden}
							onClick={() => onHiddenSourcesChange(toggled(hiddenSources, source))}
							className={`${ROW} ${hidden ? 'opacity-40' : ''}`}
						>
							<span
								className="h-3 w-3 rounded-full border-2"
								style={{
									borderColor: term,
									backgroundColor: nodeTint(term),
									boxShadow:
										source === TermSource.Glossary
											? `inset 0 0 0 2px ${DOCUMENT_SOURCE_MARKER_COLOR}`
											: undefined,
								}}
							/>
							{t(labelKey, { count: sources.get(source) ?? 0 })}
						</button>
					);
				})}
			</div>
			<label className="flex cursor-pointer items-center gap-1.5 px-1 text-xs font-medium text-foreground">
				<input
					type="checkbox"
					checked={showCites}
					onChange={(event) => onShowCitesChange(event.target.checked)}
					className="h-3.5 w-3.5 accent-primary"
				/>
				{t('exploration.legend.showCitations')}
			</label>
		</div>
	);
};
