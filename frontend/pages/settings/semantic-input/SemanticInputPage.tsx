// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useCallback, useEffect, useRef, useState } from 'react';
import { Icon, IconName } from '@/common/icons';
import { INPUT_CLASS, TEXTAREA_CLASS } from '@/common/fieldClasses';
import { SkeletonBlock, SkeletonTable } from '@/common/Skeleton';
import { TABLE_THEAD_CLASSNAME } from '@/common/Table';
import { Button } from '@/common/Button';
import { EmptyState } from '@/common/EmptyState';
import { Size, ButtonTheme } from '@/enums/button';
import { EmptyStateVariant } from '@/enums/emptyState';
import { ModalCreateNewItem, ConfirmModal } from '@/common/modal';
import { PopoverMenu } from '@/common/PopoverMenu';
import { notify } from '@/common/notifier';
import { acronymsApi, promptsApi, type Acronym, type Prompt } from '@/api/settings';
import { SkeletonVariant } from '@/enums/skeleton';
import { t } from '@/lib/i18n';

type SettingsSectionProps = {
	title: string;
	subtitle: string;
	prompts: Prompt[];
	loading: boolean;
	onCreate: (content: string) => Promise<void>;
	onUpdate: (id: string, content: string) => Promise<void>;
	onDelete: (id: string) => Promise<void>;
};

const PromptEditor = ({
	initialValue,
	onSave,
	onCancel,
}: {
	initialValue: string;
	onSave: (content: string) => void;
	onCancel: () => void;
}) => {
	const [value, setValue] = useState(initialValue);
	const textareaRef = useRef<HTMLTextAreaElement>(null);

	useEffect(() => {
		textareaRef.current?.focus();
	}, []);

	return (
		<div className="space-y-3 p-4">
			<div className="rounded-lg border border-border bg-card p-4">
				<span className="mb-2 block text-xs font-semibold uppercase tracking-wide text-muted-foreground">
					{t('settings.semanticInput.prompt')}
				</span>
				<div className="space-y-2">
					<textarea
						ref={textareaRef}
						value={value}
						onChange={(e) => setValue(e.target.value)}
						rows={3}
						placeholder={t('settings.semanticInput.promptPlaceholder')}
						className={`resize-y leading-relaxed ${TEXTAREA_CLASS}`}
					/>
					<div className="flex justify-end gap-2">
						<Button
							theme={ButtonTheme.Secondary}
							size={Size.SMALL}
							type="button"
							onClick={onCancel}
						>
							{t('common.actions.cancel')}
						</Button>
						<Button
							theme={ButtonTheme.Primary}
							size={Size.SMALL}
							type="button"
							onClick={() => onSave(value)}
						>
							{t('common.actions.save')}
						</Button>
					</div>
				</div>
			</div>
		</div>
	);
};

const AcronymRow = ({
	acronym,
	onEdit,
	onDelete,
}: {
	acronym: Acronym;
	onEdit: (a: Acronym) => void;
	onDelete: (a: Acronym) => void;
}) => (
	<tr className="border-b border-border transition-colors last:border-b-0 hover:bg-muted/40">
		<td className="px-3 py-2 font-medium text-foreground">{acronym.name}</td>
		<td className="px-3 py-2 wrap-anywhere text-foreground">{acronym.description}</td>
		<td className="relative px-2 py-2 text-right">
			<PopoverMenu
				items={[
					{
						label: t('common.actions.edit'),
						icon: <Icon name={IconName.Pencil} className="h-3.5 w-3.5" />,
						onClick: () => onEdit(acronym),
					},
					{
						label: t('common.actions.delete'),
						icon: <Icon name={IconName.Trash} className="h-3.5 w-3.5" />,
						onClick: () => onDelete(acronym),
						danger: true,
					},
				]}
				trigger={({ toggle }) => (
					<Button
						theme={ButtonTheme.IconNeutral}
						size={Size.SMALL}
						iconOnly
						type="button"
						onClick={toggle}
					>
						<Icon name={IconName.DotsVertical} className="h-4 w-4" />
					</Button>
				)}
			/>
		</td>
	</tr>
);

const AcronymsSection = () => {
	const [acronyms, setAcronyms] = useState<Acronym[]>([]);
	const [loading, setLoading] = useState(true);
	const [modalOpen, setModalOpen] = useState(false);
	const [editingAcronym, setEditingAcronym] = useState<Acronym | null>(null);
	const [confirmDelete, setConfirmDelete] = useState<Acronym | null>(null);
	const [name, setName] = useState('');
	const [description, setDescription] = useState('');
	const [nameExists, setNameExists] = useState(false);
	const [checkingName, setCheckingName] = useState(false);
	const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

	const isEditing = editingAcronym !== null;

	const fetchAcronyms = useCallback(async () => {
		setLoading(true);
		try {
			const data = await acronymsApi.get();
			setAcronyms(data);
		} catch {
			setAcronyms([]);
		} finally {
			setLoading(false);
		}
	}, []);

	useEffect(() => {
		fetchAcronyms();
	}, [fetchAcronyms]);

	useEffect(() => {
		const trimmed = name.trim();
		if (!trimmed || (isEditing && trimmed === editingAcronym.name)) {
			setNameExists(false);
			setCheckingName(false);
			return;
		}

		setCheckingName(true);
		if (debounceRef.current) clearTimeout(debounceRef.current);

		debounceRef.current = setTimeout(async () => {
			try {
				const { exists } = await acronymsApi.checkName(trimmed);
				setNameExists(exists);
			} catch {
				setNameExists(false);
			} finally {
				setCheckingName(false);
			}
		}, 1000);

		return () => {
			if (debounceRef.current) clearTimeout(debounceRef.current);
		};
	}, [name, isEditing, editingAcronym]);

	const openAddModal = () => {
		setEditingAcronym(null);
		setName('');
		setDescription('');
		setModalOpen(true);
	};

	const openEditModal = (a: Acronym) => {
		setEditingAcronym(a);
		setName(a.name);
		setDescription(a.description);
		setModalOpen(true);
	};

	const handleClose = () => {
		setModalOpen(false);
		setEditingAcronym(null);
		setName('');
		setDescription('');
		setNameExists(false);
		setCheckingName(false);
		if (debounceRef.current) clearTimeout(debounceRef.current);
	};

	const canSubmit = name.trim() && description.trim() && !nameExists && !checkingName;

	const handleSubmit = async () => {
		if (!canSubmit) return;
		try {
			if (isEditing) {
				await acronymsApi.update(editingAcronym.id, {
					name: name.trim(),
					description: description.trim(),
				});
			} else {
				await acronymsApi.create({ name: name.trim(), description: description.trim() });
			}
			notify.success(
				isEditing
					? t('settings.semanticInput.glossarySaved')
					: t('settings.semanticInput.glossaryAdded'),
				name.trim(),
			);
		} catch {
			notify.error(t('settings.semanticInput.glossaryNotSaved'));
		}
		handleClose();
		await fetchAcronyms();
	};

	const handleDelete = async () => {
		if (!confirmDelete) return;
		const response = await acronymsApi.delete(confirmDelete.id);
		if (response.ok)
			notify.success(t('settings.semanticInput.glossaryDeleted'), confirmDelete.name);
		else notify.error(t('settings.semanticInput.glossaryNotDeleted'));
		setConfirmDelete(null);
		await fetchAcronyms();
	};

	const hasAcronyms = acronyms.length > 0;

	return (
		<div className="rounded-lg border border-border bg-card p-5 shadow-sm">
			<div className="flex items-center justify-between">
				<div className="flex items-baseline gap-2">
					<h2 className="text-sm font-semibold text-foreground">
						{t('settings.semanticInput.glossary')}
					</h2>
					<span className="text-sm text-muted-foreground">
						{t('settings.semanticInput.glossaryHelp')}
					</span>
				</div>
				{hasAcronyms && (
					<Button
						theme={ButtonTheme.Soft}
						size={Size.REGULAR}
						type="button"
						onClick={openAddModal}
					>
						<Icon name={IconName.Plus} />
						{t('common.actions.add')}
					</Button>
				)}
			</div>

			{loading ? (
				<div
					className="mt-4"
					role="status"
					aria-label={t('settings.semanticInput.loadingGlossary')}
				>
					<SkeletonTable columns={3} rows={5} />
				</div>
			) : hasAcronyms ? (
				<div className="mt-4 overflow-visible rounded-md border border-border">
					<table className="w-full min-w-[28rem] text-left text-sm">
						<thead>
							<tr className={TABLE_THEAD_CLASSNAME}>
								<th className="px-3 py-2">{t('common.fields.name')}</th>
								<th className="px-3 py-2">{t('common.fields.description')}</th>
								<th className="w-10" />
							</tr>
						</thead>
						<tbody>
							{acronyms.map((a) => (
								<AcronymRow
									key={a.id}
									acronym={a}
									onEdit={openEditModal}
									onDelete={setConfirmDelete}
								/>
							))}
						</tbody>
					</table>
				</div>
			) : (
				<EmptyState
					variant={EmptyStateVariant.Inline}
					title={t('settings.semanticInput.glossaryEmpty')}
					action={{
						label: t('settings.semanticInput.addDefinition'),
						icon: IconName.Plus,
						onClick: openAddModal,
					}}
					className="mt-4 rounded-lg border border-dashed border-input bg-card/70"
				/>
			)}

			<ModalCreateNewItem
				open={modalOpen}
				onClose={handleClose}
				title={
					isEditing
						? t('settings.semanticInput.editDefinition')
						: t('settings.semanticInput.addGlossaryDefinition')
				}
				submitLabel={t('common.actions.save')}
				onSubmit={handleSubmit}
				canSubmit={Boolean(canSubmit)}
			>
				<div>
					<label className="mb-1.5 block text-sm font-medium text-foreground">
						{t('common.fields.name')}
					</label>
					<input
						type="text"
						value={name}
						onChange={(e) => setName(e.target.value)}
						placeholder={t('common.fields.name')}
						className={INPUT_CLASS}
						aria-invalid={nameExists || undefined}
					/>
					{nameExists && (
						<p className="mt-1 text-xs text-destructive-foreground">
							{t('settings.semanticInput.acronymExists')}
						</p>
					)}
					{checkingName && name.trim() && (
						<p className="mt-1 text-xs text-muted-foreground">
							{t('settings.semanticInput.checkingName')}
						</p>
					)}
				</div>
				<div>
					<label className="mb-1.5 block text-sm font-medium text-foreground">
						{t('common.fields.description')}
					</label>
					<textarea
						value={description}
						onChange={(e) => setDescription(e.target.value)}
						placeholder={t('settings.semanticInput.descriptionPlaceholder')}
						rows={4}
						className={`resize-y ${TEXTAREA_CLASS}`}
					/>
				</div>
			</ModalCreateNewItem>

			<ConfirmModal
				open={confirmDelete !== null}
				title={t('settings.semanticInput.deleteAcronym')}
				message={t('settings.semanticInput.deleteAcronymConfirm')}
				onConfirm={handleDelete}
				onCancel={() => setConfirmDelete(null)}
			/>
		</div>
	);
};

const SettingsSection = ({
	title,
	subtitle,
	prompts,
	loading,
	onCreate,
	onUpdate,
	onDelete,
}: SettingsSectionProps) => {
	const hasPrompts = prompts.length > 0;
	const [editing, setEditing] = useState(false);

	const handleButtonClick = () => {
		setEditing(true);
	};

	const handleSave = async (content: string) => {
		const trimmed = content.trim();
		if (hasPrompts) {
			if (trimmed) {
				await onUpdate(prompts[0].id, trimmed);
			} else {
				await onDelete(prompts[0].id);
			}
		} else if (trimmed) {
			await onCreate(trimmed);
		}
		setEditing(false);
	};

	const handleCancel = () => {
		setEditing(false);
	};

	return (
		<div className="rounded-lg border border-border bg-card">
			<div className="flex items-center justify-between border-b border-border px-5 py-3.5">
				<div className="flex items-baseline gap-2">
					<h2 className="text-sm font-semibold text-foreground">{title}</h2>
					<span className="text-sm text-muted-foreground">{subtitle}</span>
				</div>
				<Button
					theme={ButtonTheme.Outline}
					size={Size.SMALL}
					type="button"
					onClick={handleButtonClick}
				>
					<Icon name={hasPrompts ? IconName.Pencil : IconName.Plus} />
					{hasPrompts ? t('common.actions.edit') : t('common.actions.add')}
				</Button>
			</div>

			{editing ? (
				<PromptEditor
					initialValue={hasPrompts ? prompts[0].content : ''}
					onSave={handleSave}
					onCancel={handleCancel}
				/>
			) : hasPrompts ? (
				<div className="space-y-3 p-4">
					<div className="rounded-lg border border-border bg-card p-4">
						<span className="mb-2 block text-xs font-semibold uppercase tracking-wide text-muted-foreground">
							{t('settings.semanticInput.prompt')}
						</span>
						<p className="whitespace-pre-wrap wrap-anywhere text-sm leading-relaxed text-foreground">
							{prompts[0].content}
						</p>
					</div>
				</div>
			) : loading ? (
				<div
					className="space-y-3 rounded-b-lg bg-muted/40 p-4"
					role="status"
					aria-label={t('settings.semanticInput.loadingPrompts')}
				>
					<SkeletonBlock className="h-3 w-20" />
					<SkeletonBlock variant={SkeletonVariant.RECTANGLE} className="h-24 w-full" />
				</div>
			) : (
				<EmptyState
					variant={EmptyStateVariant.Inline}
					icon={IconName.ChatBubble}
					title={t('settings.semanticInput.noPrompt')}
					className="rounded-b-lg bg-muted/40"
				/>
			)}
		</div>
	);
};

export function SemanticInputPage() {
	const [prompts, setPrompts] = useState<Prompt[]>([]);
	const [loading, setLoading] = useState(true);
	const [error, setError] = useState<string | null>(null);

	const fetchPrompts = useCallback(async () => {
		try {
			setError(null);
			const data = await promptsApi.get();
			setPrompts(data);
		} catch {
			setError(t('settings.semanticInput.loadFailed'));
		} finally {
			setLoading(false);
		}
	}, []);

	useEffect(() => {
		fetchPrompts();
	}, [fetchPrompts]);

	const handleCreate = async (content: string) => {
		try {
			setError(null);
			const created = await promptsApi.create({ content });
			setPrompts((prev) => [created, ...prev]);
			notify.success(t('settings.semanticInput.promptAdded'));
		} catch {
			setError(t('settings.semanticInput.createFailed'));
		}
	};

	const handleUpdate = async (id: string, content: string) => {
		try {
			setError(null);
			const updated = await promptsApi.update(id, { content });
			setPrompts((prev) => prev.map((p) => (p.id === id ? updated : p)));
			notify.success(t('settings.semanticInput.promptSaved'));
		} catch {
			setError(t('settings.semanticInput.saveFailed'));
		}
	};

	const handleDelete = async (id: string) => {
		try {
			setError(null);
			await promptsApi.delete(id);
			setPrompts((prev) => prev.filter((p) => p.id !== id));
			notify.success(t('settings.semanticInput.promptDeleted'));
		} catch {
			setError(t('settings.semanticInput.deleteFailed'));
		}
	};

	return (
		<>
			{error ? (
				<div className="shrink-0 border-b border-destructive/30 bg-destructive/10 px-5 py-3 text-sm text-destructive-foreground">
					{error}
				</div>
			) : null}

			<main className="min-h-0 min-w-0 flex-1 overflow-y-auto bg-background px-5 py-5">
				<div className="w-full max-w-5xl space-y-5">
					<SettingsSection
						title={t('settings.semanticInput.customPrompts')}
						subtitle={t('settings.semanticInput.customPromptsHelp')}
						prompts={prompts}
						loading={loading}
						onCreate={handleCreate}
						onUpdate={handleUpdate}
						onDelete={handleDelete}
					/>
					<AcronymsSection />
				</div>
			</main>
		</>
	);
}
