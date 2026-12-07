// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useState, type ReactNode } from 'react';

import { entitiesApi } from '@/api/entities';
import { Button } from '@/common/Button';
import { CHECKBOX_CLASS, SELECT_CLASS } from '@/common/fieldClasses';
import { notify } from '@/common/notifier';
import { ButtonTheme, Size } from '@/enums/button';
import { EntityColumnState } from '@/enums/entities';
import { formatNumber, t, tx, type TextKey } from '@/lib/i18n';
import type { EntityColumn, EntitySpelling, ResolvedEntity } from '@/types/entities';

/** Entities per page. */
export const ENTITY_PAGE_SIZE = 25;

const METHODS: Record<string, TextKey> = {
	normalised: 'terms.entities.method.normalised',
	rule: 'terms.entities.method.rule',
	embedding: 'terms.entities.method.embedding',
	model: 'terms.entities.method.model',
	person: 'terms.entities.method.person',
};

const methodLabel = (method: string): string => (method in METHODS ? t(METHODS[method]) : method);

const columnPath = (column: EntityColumn): string =>
	[column.database_name, column.schema_name, column.table_name, column.column_name]
		.filter(Boolean)
		.join('.');

const spellingPath = (spelling: EntitySpelling): string =>
	[spelling.database_name, spelling.schema_name, spelling.table_name, spelling.column_name]
		.filter(Boolean)
		.join('.');

const entityLabel = (entity: ResolvedEntity): string =>
	entity.name ?? t('terms.entities.nameWithheld');

const spellingValue = (spelling: EntitySpelling) => (
	<span className="font-medium text-foreground">{spelling.raw_value}</span>
);

const spellingPathNode = (spelling: EntitySpelling) => (
	<span className="font-mono">{spellingPath(spelling)}</span>
);

const Heading = ({ children }: { children: ReactNode }) => (
	<h3 className="mb-2 text-sm font-semibold text-foreground">{children}</h3>
);

const Empty = ({ children }: { children: ReactNode }) => (
	<p className="text-sm text-muted-foreground">{children}</p>
);

type ColumnListProps = {
	label: string;
	columns: EntityColumn[];
	empty: string;
	actions?: (column: EntityColumn) => ReactNode;
};

const ColumnList = ({ label, columns, empty, actions }: ColumnListProps) =>
	columns.length === 0 ? (
		<Empty>{empty}</Empty>
	) : (
		<ul aria-label={label} className="divide-y divide-border">
			{columns.map((column) => (
				<li key={column.column_id} className="flex items-start justify-between gap-4 py-2">
					<div className="min-w-0 text-sm">
						<p className="font-mono text-foreground">
							{columnPath(column)}
							{column.pii && (
								<span className="ml-2 rounded bg-warning/15 px-1.5 py-0.5 font-sans text-xs text-warning-foreground">
									{t('terms.entities.personalData')}
								</span>
							)}
						</p>
						<p className="text-xs text-muted-foreground">
							{column.state === EntityColumnState.Proposed
								? t('terms.entities.proposedBy', {
										who: column.proposer ?? column.proposed_by,
									})
								: t('terms.entities.certifiedBy', {
										who: column.decided_by ?? t('terms.entities.unknownPerson'),
									})}
							{column.reason ? `: ${column.reason}` : ''}
						</p>
					</div>
					{actions && <div className="flex shrink-0 gap-2">{actions(column)}</div>}
				</li>
			))}
		</ul>
	);

type EntityRowProps = {
	entity: ResolvedEntity;
	canEdit: boolean;
	selected: boolean;
	busy: boolean;
	onSelect: (id: string, selected: boolean) => void;
	onSplit: (entity: ResolvedEntity, spelling: EntitySpelling) => void;
};

const EntityRow = ({ entity, canEdit, selected, busy, onSelect, onSplit }: EntityRowProps) => (
	<li className="py-3">
		<div className="flex items-center gap-2 text-sm">
			{canEdit && (
				<input
					type="checkbox"
					className={CHECKBOX_CLASS}
					aria-label={t('terms.compact.selectNamed', { name: entityLabel(entity) })}
					checked={selected}
					onChange={(event) => onSelect(entity.id, event.target.checked)}
				/>
			)}
			<span
				className={
					entity.name ? 'font-medium text-foreground' : 'italic text-muted-foreground'
				}
			>
				{entityLabel(entity)}
			</span>
			<span className="text-xs text-muted-foreground">
				{entity.withheld > 0
					? t('terms.entities.spellingsWithheld', {
							count: entity.spelling_count,
							withheld: entity.withheld,
						})
					: t('terms.entities.spellings', { count: entity.spelling_count })}
			</span>
		</div>
		{entity.spellings.length > 0 && (
			<ul className="mt-1 space-y-1 pl-6">
				{entity.spellings.map((spelling) => (
					<li
						key={`${spelling.source}|${spelling.source_version}|${spelling.column_name}|${spelling.raw_value}`}
						className="flex items-center justify-between gap-4 text-xs text-foreground"
					>
						<span className="min-w-0">
							{spelling.method === 'person'
								? tx('terms.entities.spellingByPerson', {
										value: spellingValue(spelling),
										path: spellingPathNode(spelling),
										method: methodLabel(spelling.method),
										person: spelling.decided_by,
									})
								: tx('terms.entities.spellingScored', {
										value: spellingValue(spelling),
										path: spellingPathNode(spelling),
										method: methodLabel(spelling.method),
										score: formatNumber(spelling.score, {
											minimumFractionDigits: 2,
											maximumFractionDigits: 2,
										}),
									})}
						</span>
						{canEdit && entity.spelling_count > 1 && (
							<Button
								theme={ButtonTheme.Minimal}
								size={Size.SMALL}
								type="button"
								disabled={busy}
								aria-label={t('terms.entities.splitNamed', {
									value: spelling.raw_value,
								})}
								onClick={() => onSplit(entity, spelling)}
							>
								{t('terms.entities.split')}
							</Button>
						)}
					</li>
				))}
			</ul>
		)}
	</li>
);

type TermEntitiesSectionProps = {
	termId: string;
	/** May certify and reject columns, and merge and split entities. */
	canEdit: boolean;
};

/**
 * A Term's entity columns, proposed and certified, and its entities with
 * their spellings. Values the caller may not read arrive withheld from the
 * backend and are shown as counts.
 */
export const TermEntitiesSection = ({ termId, canEdit }: TermEntitiesSectionProps) => {
	const [columns, setColumns] = useState<EntityColumn[]>([]);
	const [entities, setEntities] = useState<ResolvedEntity[]>([]);
	const [total, setTotal] = useState(0);
	const [skip, setSkip] = useState(0);
	const [reloads, setReloads] = useState(0);
	const [selected, setSelected] = useState<string[]>([]);
	const [into, setInto] = useState<string | null>(null);
	const [busy, setBusy] = useState(false);
	const [error, setError] = useState<string | null>(null);

	useEffect(() => {
		let cancelled = false;
		void Promise.all([
			entitiesApi.columns(termId, [EntityColumnState.Proposed, EntityColumnState.Certified]),
			entitiesApi.list(termId, { skip, limit: ENTITY_PAGE_SIZE }),
		]).then(([columnsRes, entitiesRes]) => {
			if (cancelled) return;
			setColumns(columnsRes.error ? [] : (columnsRes.data ?? []));
			setEntities(entitiesRes.error ? [] : (entitiesRes.data ?? []));
			setTotal(entitiesRes.error ? 0 : (entitiesRes.total ?? 0));
			setError((columnsRes.error ? columnsRes.message : entitiesRes.message) ?? null);
		});
		return () => {
			cancelled = true;
		};
	}, [termId, skip, reloads]);

	const act = async (
		call: () => Promise<{ error?: boolean; message?: string }>,
		done: string,
	) => {
		setBusy(true);
		const res = await call();
		setBusy(false);
		if (res.error) {
			setError(res.message ?? t('terms.entities.notSaved'));
			return;
		}
		setError(null);
		notify.success(done);
		setSelected([]);
		setInto(null);
		setReloads((n) => n + 1);
	};

	const onSelect = (id: string, checked: boolean) =>
		setSelected((current) =>
			checked ? [...current, id] : current.filter((other) => other !== id),
		);

	const proposed = columns.filter((column) => column.state === EntityColumnState.Proposed);
	const certified = columns.filter((column) => column.state === EntityColumnState.Certified);
	const keep = into != null && selected.includes(into) ? into : (selected[0] ?? null);
	const named = new Map(entities.map((entity) => [entity.id, entityLabel(entity)]));

	return (
		<section
			aria-label={t('terms.entities.title')}
			className="mx-6 mb-8 space-y-6 rounded-lg border border-border p-5"
		>
			<header>
				<h2 className="text-base font-semibold text-foreground">
					{t('terms.entities.title')}
				</h2>
				<p className="text-sm text-muted-foreground">{t('terms.entities.help')}</p>
			</header>

			{error && (
				<p
					role="alert"
					className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive-foreground"
				>
					{error}
				</p>
			)}

			<div>
				<Heading>{t('terms.entities.proposed')}</Heading>
				<ColumnList
					label={t('terms.entities.proposed')}
					columns={proposed}
					empty={t('terms.entities.proposedEmpty')}
					actions={
						canEdit
							? (column) => (
									<>
										<Button
											theme={ButtonTheme.Soft}
											size={Size.SMALL}
											type="button"
											disabled={busy}
											aria-label={t('terms.entities.certifyNamed', {
												path: columnPath(column),
											})}
											onClick={() =>
												act(
													() =>
														entitiesApi.certifyColumn(
															termId,
															column.column_id,
														),
													t('terms.entities.columnCertified'),
												)
											}
										>
											{t('terms.compact.certify')}
										</Button>
										<Button
											theme={ButtonTheme.DangerSubtle}
											size={Size.SMALL}
											type="button"
											disabled={busy}
											aria-label={t('terms.entities.rejectNamed', {
												path: columnPath(column),
											})}
											onClick={() =>
												act(
													() =>
														entitiesApi.rejectColumn(
															termId,
															column.column_id,
														),
													t('terms.entities.columnRejected'),
												)
											}
										>
											{t('terms.entities.reject')}
										</Button>
									</>
								)
							: undefined
					}
				/>
			</div>

			<div>
				<Heading>{t('terms.entities.certified')}</Heading>
				<ColumnList
					label={t('terms.entities.certified')}
					columns={certified}
					empty={t('terms.entities.certifiedEmpty')}
				/>
			</div>

			<div>
				<Heading>{t('terms.entities.countTitle', { count: total })}</Heading>
				{canEdit && selected.length >= 2 && keep != null && (
					<div className="mb-2 flex flex-wrap items-center gap-2 rounded-lg bg-muted/50 px-3 py-2 text-sm">
						<label htmlFor={`merge-into-${termId}`}>
							{t('terms.entities.mergeInto', { count: selected.length })}
						</label>
						<select
							id={`merge-into-${termId}`}
							value={keep}
							onChange={(event) => setInto(event.target.value)}
							className={SELECT_CLASS}
						>
							{selected.map((id) => (
								<option key={id} value={id}>
									{named.get(id) ?? id}
								</option>
							))}
						</select>
						<Button
							theme={ButtonTheme.Primary}
							size={Size.SMALL}
							type="button"
							disabled={busy}
							onClick={() =>
								act(
									() =>
										entitiesApi.merge(
											termId,
											keep,
											selected.filter((id) => id !== keep),
										),
									t('terms.entities.merged'),
								)
							}
						>
							{t('terms.entities.merge')}
						</Button>
					</div>
				)}
				{entities.length === 0 ? (
					<Empty>{t('terms.entities.resolvedEmpty')}</Empty>
				) : (
					<ul
						aria-label={t('terms.entities.resolved')}
						className="divide-y divide-border"
					>
						{entities.map((entity) => (
							<EntityRow
								key={entity.id}
								entity={entity}
								canEdit={canEdit}
								selected={selected.includes(entity.id)}
								busy={busy}
								onSelect={onSelect}
								onSplit={(from, spelling) =>
									act(
										() =>
											entitiesApi.split(termId, from.id, {
												source: spelling.source,
												source_version: spelling.source_version,
												column_name: spelling.column_name,
												raw_value: spelling.raw_value,
											}),
										t('terms.entities.splitDone'),
									)
								}
							/>
						))}
					</ul>
				)}
				{total > ENTITY_PAGE_SIZE && (
					<div className="mt-3 flex items-center gap-3 text-sm text-muted-foreground">
						<Button
							theme={ButtonTheme.Secondary}
							size={Size.SMALL}
							type="button"
							disabled={skip === 0}
							onClick={() => setSkip(Math.max(0, skip - ENTITY_PAGE_SIZE))}
						>
							{t('terms.entities.previous')}
						</Button>
						<span>
							{t('terms.entities.range', {
								from: skip + 1,
								to: Math.min(skip + ENTITY_PAGE_SIZE, total),
								total,
							})}
						</span>
						<Button
							theme={ButtonTheme.Secondary}
							size={Size.SMALL}
							type="button"
							disabled={skip + ENTITY_PAGE_SIZE >= total}
							onClick={() => setSkip(skip + ENTITY_PAGE_SIZE)}
						>
							{t('terms.entities.next')}
						</Button>
					</div>
				)}
			</div>
		</section>
	);
};
