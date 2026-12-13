// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';

import { sourcesApi } from '@/api/sources';
import { Button } from '@/common/Button';
import { CHECKBOX_CLASS, INPUT_CLASS, SELECT_CLASS } from '@/common/fieldClasses';
import { ConfirmModal, Modal, ModalBody, ModalFooter, ModalTitle } from '@/common/modal';
import { SkeletonRows } from '@/common/Skeleton';
import { TagInput, type TagInputHandle } from '@/common/TagInput';
import { ButtonTheme, Size } from '@/enums/button';
import { t } from '@/lib/i18n';
import type {
	AvailableFeatureGroup,
	AvailableTables,
	FeatureGroupRef,
	Source,
	SourceEntry,
	SourcesWritten,
} from '@/types/sources';
import { FEATURE_GROUPS_SCHEMA, RemovalConsequences } from './sourceTexts';

type Kind = 'data_source' | 'feature_groups';
type Mode = 'all' | 'chosen';

/** A table or a feature group the source may select. */
type Item = {
	key: string;
	label: string;
	/** Whether the source's entry in `ontology.yaml` selects it now. */
	selected: boolean;
	group?: FeatureGroupRef;
};

/** A change that takes tables out of a source, held until it is confirmed. */
type Leaving = {
	entry: SourceEntry;
	named: string[];
	patterns: string[];
};

type Asked = { name: string; database?: string };

/** Names shown in a confirmation before the rest are counted. */
const NAMES_SHOWN = 20;

const RADIO_CLASS = `mt-0.5 ${CHECKBOX_CLASS}`;

const listTables = async (asked: Asked | null): Promise<AvailableTables> => {
	const res = await sourcesApi.tables(asked?.name ?? '', asked?.database);
	if (res.error) throw new Error(res.message ?? t('settings.sources.dialog.listFailed'));
	return res;
};

const listFeatureGroups = async (): Promise<AvailableFeatureGroup[]> => {
	const res = await sourcesApi.featureGroups();
	if (res.error) throw new Error(res.message ?? t('settings.sources.dialog.groupsFailed'));
	return res.feature_groups;
};

const shown = (names: string[]): string =>
	names.length > NAMES_SHOWN
		? t('settings.sources.andMore', {
				names: names.slice(0, NAMES_SHOWN).join(', '),
				count: names.length - NAMES_SHOWN,
			})
		: names.join(', ');

export type SourceDialogProps = {
	/** The source whose tables are changed; null to add one. */
	source: Source | null;
	/** Whether `ontology.yaml` has a feature groups entry already, which is changed, not added. */
	featureGroupsTaken: boolean;
	onClose: () => void;
	/** The change was written to `ontology.yaml`; `name` is the source's schema. */
	onSaved: (name: string, written: SourcesWritten) => void;
};

export const SourceDialog = ({
	source,
	featureGroupsTaken,
	onClose,
	onSaved,
}: SourceDialogProps) => {
	const configured = source?.configured ?? null;
	const adding = configured == null;
	const [kind, setKind] = useState<Kind>(
		configured != null && 'feature_groups' in configured ? 'feature_groups' : 'data_source',
	);
	const [name, setName] = useState(
		configured != null && 'data_source' in configured ? configured.data_source : '',
	);
	const [asked, setAsked] = useState<Asked | null>(
		configured != null && 'data_source' in configured
			? { name: configured.data_source, database: configured.database ?? undefined }
			: null,
	);
	const [mode, setMode] = useState<Mode>(() => {
		if (configured == null) return 'all';
		const selection =
			'data_source' in configured ? configured.tables : configured.feature_groups;
		return selection === 'all' ? 'all' : 'chosen';
	});
	const [except, setExcept] = useState<string[]>(configured?.exclude ?? []);
	// Null until the member ticks a box: the selection is then what the entry selects.
	const [touched, setTouched] = useState<Set<string> | null>(null);
	const [filter, setFilter] = useState('');
	const [saving, setSaving] = useState(false);
	const [saveError, setSaveError] = useState<string | null>(null);
	const [leaving, setLeaving] = useState<Leaving | null>(null);
	const exceptRef = useRef<TagInputHandle>(null);

	const tablesQuery = useQuery({
		queryKey: ['sources', 'available', 'tables', asked?.name, asked?.database ?? null],
		queryFn: () => listTables(asked),
		enabled: kind === 'data_source' && asked != null,
		staleTime: 0,
		gcTime: 0,
		retry: false,
	});
	const groupsQuery = useQuery({
		queryKey: ['sources', 'available', 'feature-groups'],
		queryFn: listFeatureGroups,
		enabled: kind === 'feature_groups',
		staleTime: 0,
		gcTime: 0,
		retry: false,
	});

	const ofDataSource = kind === 'data_source';
	// A listing answers for the name it was asked with, not for one typed since.
	const listing = ofDataSource && asked?.name === name.trim() ? tablesQuery.data : undefined;
	const loading = ofDataSource ? asked != null && tablesQuery.isFetching : groupsQuery.isFetching;
	const listError = ofDataSource
		? asked?.name === name.trim()
			? tablesQuery.error
			: null
		: groupsQuery.error;

	let items: Item[] | null = null;
	if (ofDataSource) {
		if (listing?.database != null)
			items = listing.tables.map((table) => ({
				key: table.name,
				label: table.name,
				selected: table.selected,
			}));
	} else if (groupsQuery.data != null) {
		items = groupsQuery.data.map((group) => ({
			key: `${group.name}@${group.version}`,
			label: t('settings.sources.featureGroupVersion', {
				name: group.name,
				version: String(group.version),
			}),
			selected: group.selected,
			group: { name: group.name, version: group.version },
		}));
	}
	const checked =
		touched ?? new Set((items ?? []).filter((item) => item.selected).map((item) => item.key));
	const chosen = (items ?? []).filter((item) => checked.has(item.key));
	const wanted = filter.trim().toLowerCase();
	const visible = (items ?? []).filter((item) => item.label.toLowerCase().includes(wanted));
	const unlisted = listing?.unlisted ?? [];
	const sourceName = ofDataSource ? name.trim() : FEATURE_GROUPS_SCHEMA;
	const canSubmit = items != null && (mode === 'all' || chosen.length > 0);

	const list = () => {
		const trimmed = name.trim();
		if (trimmed === '') return;
		setTouched(null);
		setFilter('');
		if (asked?.name === trimmed && asked.database == null) void tablesQuery.refetch();
		else setAsked({ name: trimmed });
	};

	const chooseKind = (next: Kind) => {
		setKind(next);
		setTouched(null);
		setFilter('');
		setSaveError(null);
	};

	const chooseDatabase = (database: string) => {
		if (asked == null) return;
		setAsked({ name: asked.name, database: database || undefined });
		setTouched(null);
		setFilter('');
	};

	const toggle = (key: string) => {
		const next = new Set(checked);
		if (!next.delete(key)) next.add(key);
		setTouched(next);
	};

	const save = async (entry: SourceEntry) => {
		setSaving(true);
		setSaveError(null);
		const res = await (adding ? sourcesApi.add(entry) : sourcesApi.change(entry));
		setSaving(false);
		if (res.error) {
			setSaveError(
				res.message ??
					t(adding ? 'settings.sources.addFailed' : 'settings.sources.changeFailed'),
			);
			return;
		}
		onSaved(sourceName, res);
	};

	const submit = () => {
		if (!canSubmit || items == null) return;
		// A pattern typed and not yet entered counts.
		const excluded = mode === 'all' ? (exceptRef.current?.flush() ?? except) : [];
		const exclude = excluded.length > 0 ? { exclude: excluded } : {};
		let entry: SourceEntry;
		if (ofDataSource) {
			// Named where the data source lists several, and where the entry named it.
			const database =
				(listing?.databases.length ?? 0) > 1
					? listing?.database
					: configured != null && 'data_source' in configured
						? configured.database
						: null;
			const base = { data_source: sourceName, ...(database ? { database } : {}) };
			entry =
				mode === 'all'
					? { ...base, tables: 'all', ...exclude }
					: { ...base, tables: chosen.map((item) => item.key) };
		} else {
			entry =
				mode === 'all'
					? { feature_groups: 'all', ...exclude }
					: {
							feature_groups: chosen.flatMap((item) =>
								item.group ? [item.group] : [],
							),
						};
		}
		if (adding) {
			void save(entry);
			return;
		}
		const named = [
			...(mode === 'chosen'
				? items
						.filter((item) => item.selected && !checked.has(item.key))
						.map((item) => item.label)
				: []),
			...unlisted,
		];
		const before = configured.exclude ?? [];
		const patterns = excluded.filter((pattern) => !before.includes(pattern));
		if (named.length > 0 || patterns.length > 0) setLeaving({ entry, named, patterns });
		else void save(entry);
	};

	return (
		<>
			<Modal open={leaving == null} onClose={onClose} className="w-full max-w-xl">
				<ModalTitle onClose={onClose}>
					{adding
						? t('settings.sources.dialog.addTitle')
						: t('settings.sources.dialog.changeTitle', { name: sourceName })}
				</ModalTitle>
				<ModalBody>
					{adding && (
						<fieldset>
							<legend className="text-xs font-medium text-foreground">
								{t('settings.sources.dialog.kind')}
							</legend>
							<div className="mt-2 space-y-2">
								<label className="flex cursor-pointer items-start gap-2 text-sm text-foreground">
									<input
										type="radio"
										name="source-kind"
										checked={ofDataSource}
										onChange={() => chooseKind('data_source')}
										className={RADIO_CLASS}
									/>
									{t('settings.sources.dialog.kindDataSource')}
								</label>
								<label className="flex cursor-pointer items-start gap-2 text-sm text-foreground">
									<input
										type="radio"
										name="source-kind"
										checked={!ofDataSource}
										disabled={featureGroupsTaken}
										onChange={() => chooseKind('feature_groups')}
										className={RADIO_CLASS}
									/>
									<span>
										{t('settings.sources.dialog.kindFeatureGroups')}
										{featureGroupsTaken && (
											<span className="block text-xs text-muted-foreground">
												{t('settings.sources.dialog.featureGroupsTaken')}
											</span>
										)}
									</span>
								</label>
							</div>
						</fieldset>
					)}

					{adding && ofDataSource && (
						<div className="space-y-1">
							<label
								htmlFor="source-data-source"
								className="text-xs font-medium text-foreground"
							>
								{t('settings.sources.dialog.dataSource')}
							</label>
							<div className="flex items-center gap-2">
								<input
									id="source-data-source"
									value={name}
									onChange={(event) => setName(event.target.value)}
									onKeyDown={(event) => {
										if (event.key === 'Enter') list();
									}}
									autoComplete="off"
									className={INPUT_CLASS}
								/>
								<Button
									theme={ButtonTheme.Secondary}
									size={Size.REGULAR}
									onClick={list}
									loading={loading}
									disabled={name.trim() === ''}
								>
									{t('settings.sources.dialog.list')}
								</Button>
							</div>
							<p className="text-xs text-muted-foreground">
								{t('settings.sources.dialog.dataSourceHelp')}
							</p>
						</div>
					)}

					{listError != null && (
						<p role="alert" className="text-xs text-destructive-foreground">
							{listError.message}
						</p>
					)}

					{listing != null && listing.databases.length > 1 && (
						<div className="space-y-1">
							<label
								htmlFor="source-database"
								className="text-xs font-medium text-foreground"
							>
								{t('settings.sources.dialog.database')}
							</label>
							<select
								id="source-database"
								value={listing.database ?? ''}
								onChange={(event) => chooseDatabase(event.target.value)}
								disabled={
									configured != null &&
									'data_source' in configured &&
									configured.database != null
								}
								className={`${SELECT_CLASS} w-full`}
							>
								<option value="">
									{t('settings.sources.dialog.chooseDatabase')}
								</option>
								{listing.databases.map((database) => (
									<option key={database} value={database}>
										{database}
									</option>
								))}
							</select>
							<p className="text-xs text-muted-foreground">
								{t('settings.sources.dialog.databaseHelp')}
							</p>
						</div>
					)}

					{items == null && loading && !(adding && ofDataSource) && (
						<SkeletonRows rows={3} />
					)}

					{items != null && (
						<>
							<fieldset>
								<legend className="text-xs font-medium text-foreground">
									{t('settings.sources.dialog.selection')}
								</legend>
								<div className="mt-2 space-y-2">
									<label className="flex cursor-pointer items-start gap-2 text-sm text-foreground">
										<input
											type="radio"
											name="source-mode"
											checked={mode === 'all'}
											onChange={() => setMode('all')}
											className={RADIO_CLASS}
										/>
										{ofDataSource
											? t('settings.sources.dialog.modeAllTables')
											: t('settings.sources.dialog.modeAllGroups')}
									</label>
									<label className="flex cursor-pointer items-start gap-2 text-sm text-foreground">
										<input
											type="radio"
											name="source-mode"
											checked={mode === 'chosen'}
											onChange={() => setMode('chosen')}
											className={RADIO_CLASS}
										/>
										{ofDataSource
											? t('settings.sources.dialog.modeChosenTables')
											: t('settings.sources.dialog.modeChosenGroups')}
									</label>
								</div>
							</fieldset>

							{mode === 'all' ? (
								<div className="space-y-1">
									<span className="text-xs font-medium text-foreground">
										{t('settings.sources.dialog.except')}
									</span>
									<TagInput
										ref={exceptRef}
										value={except}
										onChange={setExcept}
										ariaLabel={t('settings.sources.dialog.except')}
									/>
									<p className="text-xs text-muted-foreground">
										{t('settings.sources.dialog.exceptHelp')}
									</p>
								</div>
							) : items.length === 0 ? (
								<p className="text-sm text-muted-foreground">
									{ofDataSource
										? t('settings.sources.dialog.noTables')
										: t('settings.sources.dialog.noFeatureGroups')}
								</p>
							) : (
								<div className="space-y-2">
									<input
										value={filter}
										onChange={(event) => setFilter(event.target.value)}
										placeholder={t('settings.sources.dialog.filter')}
										aria-label={t('settings.sources.dialog.filter')}
										className={INPUT_CLASS}
									/>
									<ul className="max-h-64 overflow-y-auto rounded-lg border border-border py-1">
										{visible.map((item) => (
											<li key={item.key}>
												<label className="flex cursor-pointer items-center gap-2 px-3 py-1.5 hover:bg-muted/50">
													<input
														type="checkbox"
														checked={checked.has(item.key)}
														onChange={() => toggle(item.key)}
														className={CHECKBOX_CLASS}
													/>
													<span className="font-mono text-xs wrap-anywhere text-foreground">
														{item.label}
													</span>
												</label>
											</li>
										))}
										{visible.length === 0 && (
											<li className="px-3 py-1.5 text-xs text-muted-foreground">
												{t('settings.sources.dialog.noMatch')}
											</li>
										)}
									</ul>
									<p className="text-xs text-muted-foreground">
										{t('settings.sources.dialog.chosenCount', {
											count: chosen.length,
											total: items.length,
										})}
									</p>
								</div>
							)}

							{unlisted.length > 0 && (
								<p className="rounded-md border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning-foreground">
									{t('settings.sources.dialog.unlisted', {
										count: unlisted.length,
										names: shown(unlisted),
									})}
								</p>
							)}

							<p className="text-xs text-muted-foreground">
								{ofDataSource
									? t('settings.sources.dialog.helpDataSource')
									: t('settings.sources.dialog.helpFeatureGroups')}
							</p>
						</>
					)}

					{saveError != null && (
						<p
							role="alert"
							className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-destructive-foreground"
						>
							{saveError}
						</p>
					)}
				</ModalBody>
				<ModalFooter>
					<Button
						theme={ButtonTheme.Secondary}
						size={Size.REGULAR}
						onClick={onClose}
						disabled={saving}
					>
						{t('common.actions.cancel')}
					</Button>
					<Button
						theme={ButtonTheme.Primary}
						size={Size.REGULAR}
						onClick={submit}
						loading={saving}
						disabled={!canSubmit}
					>
						{adding ? t('settings.sources.add') : t('common.actions.save')}
					</Button>
				</ModalFooter>
			</Modal>

			<ConfirmModal
				open={leaving != null}
				title={t('settings.sources.leaveConfirm.title', { name: sourceName })}
				message={
					leaving != null && (
						<div className="space-y-2">
							{leaving.named.length > 0 && (
								<p>
									{t('settings.sources.leaveConfirm.named', {
										count: leaving.named.length,
										name: sourceName,
										names: shown(leaving.named),
									})}
								</p>
							)}
							{leaving.patterns.length > 0 && (
								<p>
									{t('settings.sources.leaveConfirm.matching', {
										name: sourceName,
										patterns: leaving.patterns.join(', '),
									})}
								</p>
							)}
							<p>{t('settings.sources.leaveConfirm.catalog')}</p>
							<p>{t('settings.sources.leaveConfirm.terms')}</p>
							<RemovalConsequences />
						</div>
					)
				}
				confirmLabel={t('settings.sources.leaveConfirm.confirm')}
				onConfirm={() => {
					if (leaving != null) return save(leaving.entry);
				}}
				onCancel={() => {
					setLeaving(null);
					setSaveError(null);
				}}
				confirming={saving}
				error={saveError}
				className="w-full max-w-lg"
			/>
		</>
	);
};
