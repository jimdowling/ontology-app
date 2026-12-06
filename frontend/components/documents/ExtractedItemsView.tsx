// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';

import { documentsApi } from '@/api/documents';
import { SELECT_CLASS } from '@/common/fieldClasses';
import { EmptyState } from '@/common/EmptyState';
import { SkeletonRows } from '@/common/Skeleton';
import { DocumentItemView } from '@/components/documents/DocumentItemView';
import { ReviewState } from '@/enums/documents';
import { EmptyStateVariant } from '@/enums/emptyState';
import { reviewStateLabel } from '@/components/documents/ReviewStateChip';
import { itemKindLabel } from '@/lib/documents';
import { t } from '@/lib/i18n';
import type { DocumentItem, DocumentSummary } from '@/types/documents';

/** The kinds of statement the items view filters on, in the order it offers them. */
const ITEM_KINDS = [
	'Term',
	'Acronym',
	'Role',
	'System',
	'Process',
	'Step',
	'BusinessRule',
	'IS_A',
	'PART_OF',
	'RELATED_TO',
	'PERFORMS',
	'USES',
	'ABOUT',
	'SAME_AS',
	'addition',
];

type ExtractedItemsViewProps = {
	/** The documents the kind filter shows; null when it leaves none out. */
	shown: DocumentSummary[] | null;
	/** Every document, for the names of those an item cites. */
	documents: DocumentSummary[];
	canDecide: boolean;
};

/**
 * What the documents state, filtered by kind, state and document, with the
 * review for a member who may decide. Under a kind filter, only what a
 * document of that kind states.
 */
export const ExtractedItemsView = ({ shown, documents, canDecide }: ExtractedItemsViewProps) => {
	const queryClient = useQueryClient();
	const [kind, setKind] = useState('');
	const [state, setState] = useState('');
	const [documentId, setDocumentId] = useState('');
	const ids = shown == null ? null : new Set(shown.map((document) => document.id));
	// A document the kind filter has since left out is no longer chosen.
	const chosen = ids == null || ids.has(documentId) ? documentId : '';
	const query = {
		kind: kind ? [kind] : undefined,
		state: state ? [state] : undefined,
		document_id: chosen || undefined,
	};
	const {
		data: items,
		error,
		isPending,
	} = useQuery({
		queryKey: ['document-items', query],
		queryFn: async (): Promise<DocumentItem[]> => {
			const res = await documentsApi.items(query);
			if (res.error) throw new Error(res.message ?? t('documents.items.loadFailed'));
			return res.data ?? [];
		},
	});
	const names = new Map(
		documents.map((document) => [document.id, document.name ?? document.path]),
	);
	const offered = shown ?? documents;
	const listed = (items ?? []).filter(
		(item) => ids == null || item.documents.some((id) => ids.has(id)),
	);
	const states = canDecide
		? [ReviewState.Extracted, ReviewState.Certified, ReviewState.Rejected]
		: [ReviewState.Extracted, ReviewState.Certified];

	const decided = (item: DocumentItem) => {
		queryClient.setQueryData<DocumentItem[]>(['document-items', query], (current) =>
			current?.map((other) =>
				other.id === item.id && other.kind === item.kind ? item : other,
			),
		);
		void queryClient.invalidateQueries({ queryKey: ['documents'] });
	};

	return (
		<div className="space-y-3">
			<div className="flex flex-wrap gap-2">
				<select
					className={SELECT_CLASS}
					value={kind}
					onChange={(event) => setKind(event.target.value)}
					aria-label={t('documents.items.kind')}
				>
					<option value="">{t('documents.items.everyKind')}</option>
					{ITEM_KINDS.map((value) => (
						<option key={value} value={value}>
							{itemKindLabel(value)}
						</option>
					))}
				</select>
				<select
					className={SELECT_CLASS}
					value={state}
					onChange={(event) => setState(event.target.value)}
					aria-label={t('documents.items.state')}
				>
					<option value="">{t('documents.items.everyState')}</option>
					{states.map((value) => (
						<option key={value} value={value}>
							{reviewStateLabel(value)}
						</option>
					))}
				</select>
				<select
					className={SELECT_CLASS}
					value={chosen}
					onChange={(event) => setDocumentId(event.target.value)}
					aria-label={t('documents.items.document')}
				>
					<option value="">{t('documents.items.everyDocument')}</option>
					{offered.map((document) => (
						<option key={document.id} value={document.id}>
							{document.name ?? document.path}
						</option>
					))}
				</select>
			</div>
			{isPending ? (
				<SkeletonRows rows={4} />
			) : error != null ? (
				<EmptyState
					variant={EmptyStateVariant.Inline}
					title={t('documents.items.loadFailedTitle')}
					description={error.message}
				/>
			) : listed.length === 0 ? (
				<p className="text-sm text-muted-foreground">
					{t('documents.items.nothingMatches')}
				</p>
			) : (
				<ul aria-label={t('documents.items.label')} className="space-y-2">
					{listed.map((item) => (
						<li
							key={`${item.kind}-${item.id}`}
							className="rounded-lg border border-border bg-card p-3"
						>
							<DocumentItemView
								item={item}
								canDecide={canDecide}
								onDecided={decided}
							/>
							{item.documents.length > 0 && item.citations.length === 0 && (
								<p className="mt-1 text-xs text-muted-foreground">
									{t('documents.items.from', {
										documents: item.documents
											.map((id) => names.get(id) ?? id)
											.join(', '),
									})}
								</p>
							)}
						</li>
					))}
				</ul>
			)}
		</div>
	);
};
