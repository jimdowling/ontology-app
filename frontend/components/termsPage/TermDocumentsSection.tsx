// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useState, type ReactNode } from 'react';

import { documentsApi } from '@/api/documents';
import { Button } from '@/common/Button';
import { DocumentItemView } from '@/components/documents/DocumentItemView';
import { ButtonTheme, Size } from '@/enums/button';
import { t } from '@/lib/i18n';
import type { DocumentItem, DocumentItemEnd } from '@/types/documents';

const HIERARCHY = new Set(['IS_A', 'PART_OF']);

/** What documents state of a Term, by what it is to the Term. */
export const termStatements = (termId: string, items: DocumentItem[]) => ({
	definitions: items.filter(
		(item) =>
			(item.kind === 'Term' && item.id === termId) ||
			(item.kind === 'addition' && item.target?.id === termId),
	),
	broader: items.filter((item) => HIERARCHY.has(item.kind) && item.source?.id === termId),
	narrower: items.filter((item) => HIERARCHY.has(item.kind) && item.target?.id === termId),
	related: items.filter((item) => item.kind === 'RELATED_TO'),
	rules: items.filter((item) => item.kind === 'ABOUT' && item.target?.id === termId),
});

const Group = ({ title, children }: { title: string; children: ReactNode }) => (
	<div>
		<h3 className="mb-2 text-sm font-semibold text-foreground">{title}</h3>
		<ul aria-label={title} className="divide-y divide-border">
			{children}
		</ul>
	</div>
);

type TermDocumentsSectionProps = {
	termId: string;
	/** May certify and reject. */
	canDecide: boolean;
	onOpenTerm: (termId: string) => void;
	/** Changes when the Term was changed outside this section, so its statements are read again. */
	epoch?: number;
};

/**
 * What documents state of a Term: its definition with its citation, its
 * synonyms and translations, and its broader, narrower and related Terms.
 * Renders nothing for a Term no document mentions.
 */
export const TermDocumentsSection = ({
	termId,
	canDecide,
	onOpenTerm,
	epoch = 0,
}: TermDocumentsSectionProps) => {
	const [items, setItems] = useState<DocumentItem[]>([]);

	useEffect(() => {
		let cancelled = false;
		void documentsApi.items({ node_id: termId }).then((res) => {
			if (!cancelled) setItems(res.error ? [] : (res.data ?? []));
		});
		return () => {
			cancelled = true;
		};
	}, [termId, epoch]);

	if (items.length === 0) return null;
	const decided = (next: DocumentItem) =>
		setItems((current) =>
			current.map((other) =>
				other.id === next.id && other.kind === next.kind ? next : other,
			),
		);
	const { definitions, broader, narrower, related, rules } = termStatements(termId, items);
	const sourceLost = items.some(
		(item) => item.kind === 'Term' && item.id === termId && item.source_lost,
	);

	const row = (item: DocumentItem, other: DocumentItemEnd | null) => (
		<li key={`${item.kind}-${item.id}`} className="space-y-1 py-3">
			<DocumentItemView item={item} canDecide={canDecide} onDecided={decided} />
			{other?.id != null && other.kind === 'Term' && (
				<Button
					theme={ButtonTheme.Minimal}
					size={Size.SMALL}
					type="button"
					onClick={() => onOpenTerm(other.id as string)}
				>
					{t('terms.documents.open', { name: other.name ?? '' })}
				</Button>
			)}
		</li>
	);
	const otherEnd = (item: DocumentItem) =>
		item.source?.id === termId ? item.target : item.source;

	return (
		<section
			aria-label={t('terms.documents.title')}
			className="mx-6 mb-8 space-y-6 rounded-lg border border-border p-5"
		>
			<header>
				<h2 className="text-base font-semibold text-foreground">
					{t('terms.documents.title')}
				</h2>
				<p className="text-sm text-muted-foreground">{t('terms.documents.help')}</p>
				{sourceLost && (
					<p className="mt-2 text-sm text-foreground">
						{t('terms.documents.sourceLost')}
					</p>
				)}
			</header>
			{definitions.length > 0 && (
				<Group title={t('terms.documents.definition')}>
					{definitions.map((item) => row(item, null))}
				</Group>
			)}
			{broader.length > 0 && (
				<Group title={t('terms.documents.broader')}>
					{broader.map((item) => row(item, item.target))}
				</Group>
			)}
			{narrower.length > 0 && (
				<Group title={t('terms.documents.narrower')}>
					{narrower.map((item) => row(item, item.source))}
				</Group>
			)}
			{related.length > 0 && (
				<Group title={t('terms.card.relatedTerms')}>
					{related.map((item) => row(item, otherEnd(item)))}
				</Group>
			)}
			{rules.length > 0 && (
				<Group title={t('terms.documents.businessRules')}>
					{rules.map((item) => row(item, null))}
				</Group>
			)}
		</section>
	);
};
