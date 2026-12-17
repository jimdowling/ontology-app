// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';

import { contextApi } from '@/api/context';
import { Button } from '@/common/Button';
import { INPUT_CLASS, TEXTAREA_CLASS } from '@/common/fieldClasses';
import { ConfirmModal } from '@/common/modal';
import { SettingsLoading } from '@/components/settings/SettingsLoading';
import { ButtonTheme, Size } from '@/enums/button';
import { t, type TextKey } from '@/lib/i18n';
import { ContextKind, type ContextFile } from '@/types/context';
import { ReviewSection } from './ReviewSection';

const KINDS: { kind: ContextKind; labelKey: TextKey }[] = [
	{ kind: ContextKind.Agents, labelKey: 'settings.context.kindAgents' },
	{ kind: ContextKind.Policy, labelKey: 'settings.context.kindPolicies' },
	{ kind: ContextKind.Skill, labelKey: 'settings.context.kindSkills' },
	{ kind: ContextKind.Guide, labelKey: 'settings.context.kindGuides' },
];

/** What a new file starts as: a skill's front matter is required. */
export const NEW_SKILL = `---
name: my-skill
description: When the agent uses this skill.
---
`;

type Open = { path: string; body: string; saved: string | null };

/** Settings, Context: the Markdown the chat agent reads beside the ontology. */
export const ContextSettingsPage = () => {
	const queryClient = useQueryClient();
	const { data: files, error: listError } = useQuery({
		queryKey: ['context'],
		queryFn: async () => {
			const res = await contextApi.list();
			if (res.error) throw new Error(res.message ?? t('settings.context.loadFailed'));
			return res.data;
		},
		staleTime: 0,
	});
	const [open, setOpen] = useState<Open | null>(null);
	const [busy, setBusy] = useState(false);
	const [error, setError] = useState<string | null>(null);
	const [deleting, setDeleting] = useState(false);

	if (files == null) return <SettingsLoading error={listError} />;

	const choose = async (file: ContextFile) => {
		setError(null);
		const res = await contextApi.read(file.path);
		if (res.error) {
			setError(res.message ?? t('settings.context.loadFailed'));
			return;
		}
		setOpen({ path: file.path, body: res.data.body, saved: file.path });
	};

	const refresh = () => queryClient.invalidateQueries({ queryKey: ['context'] });

	const save = async () => {
		if (open == null || busy) return;
		setBusy(true);
		setError(null);
		const res = await contextApi.write(open.path.trim(), open.body);
		setBusy(false);
		if (res.error) {
			setError(res.message ?? t('settings.context.saveFailed'));
			return;
		}
		setOpen({ ...open, path: open.path.trim(), saved: open.path.trim() });
		await refresh();
	};

	const remove = async () => {
		if (open?.saved == null) return;
		setBusy(true);
		const res = await contextApi.remove(open.saved);
		setBusy(false);
		setDeleting(false);
		if (res.error) {
			setError(res.message ?? t('settings.context.deleteFailed'));
			return;
		}
		setOpen(null);
		await refresh();
	};

	return (
		<div className="h-full overflow-auto p-6">
			<div className="w-full max-w-6xl">
				<h2 className="mb-1 text-base font-semibold text-foreground">
					{t('settings.context.title')}
				</h2>
				<p className="mb-4 text-sm text-muted-foreground">{t('settings.context.intro')}</p>

				<div className="flex gap-6">
					<nav className="w-64 shrink-0" aria-label={t('settings.context.files')}>
						<Button
							theme={ButtonTheme.Secondary}
							size={Size.SMALL}
							type="button"
							onClick={() => {
								setError(null);
								setOpen({
									path: 'skills/my-skill/SKILL.md',
									body: NEW_SKILL,
									saved: null,
								});
							}}
						>
							{t('settings.context.new')}
						</Button>
						{KINDS.map(({ kind, labelKey }) => {
							const ofKind = files.filter((file) => file.kind === kind);
							return (
								<section key={kind} className="mt-4">
									<h3 className="text-xs font-semibold text-muted-foreground">
										{t(labelKey)}
									</h3>
									{ofKind.length === 0 ? (
										<p className="text-xs text-muted-foreground">
											{t('settings.context.none')}
										</p>
									) : (
										<ul>
											{ofKind.map((file) => (
												<li key={file.path}>
													<button
														type="button"
														className={`w-full truncate rounded px-1 py-0.5 text-left font-mono text-xs ${
															open?.saved === file.path
																? 'bg-muted text-foreground'
																: 'text-foreground hover:bg-muted'
														}`}
														aria-current={
															open?.saved === file.path
																? 'true'
																: undefined
														}
														onClick={() => void choose(file)}
													>
														{file.path}
													</button>
												</li>
											))}
										</ul>
									)}
								</section>
							);
						})}
					</nav>

					{open == null ? (
						<p className="text-sm text-muted-foreground">
							{t('settings.context.pick')}
						</p>
					) : (
						<div className="min-w-0 flex-1">
							<input
								className={`font-mono ${INPUT_CLASS}`}
								aria-label={t('settings.context.path')}
								value={open.path}
								readOnly={open.saved != null}
								onChange={(event) => setOpen({ ...open, path: event.target.value })}
							/>
							<p className="mt-1 text-xs text-muted-foreground">
								{t('settings.context.pathHelp')}
							</p>
							<textarea
								className={`mt-3 min-h-96 resize-y font-mono ${TEXTAREA_CLASS}`}
								aria-label={t('settings.context.body')}
								spellCheck={false}
								value={open.body}
								onChange={(event) => setOpen({ ...open, body: event.target.value })}
							/>
							<div className="mt-2 flex items-center gap-2">
								<Button
									theme={ButtonTheme.Primary}
									size={Size.REGULAR}
									type="button"
									loading={busy}
									disabled={open.path.trim() === ''}
									onClick={() => void save()}
								>
									{t('settings.context.save')}
								</Button>
								{open.saved != null && (
									<Button
										theme={ButtonTheme.Secondary}
										size={Size.REGULAR}
										type="button"
										disabled={busy}
										onClick={() => setDeleting(true)}
									>
										{t('settings.context.delete')}
									</Button>
								)}
							</div>
						</div>
					)}
				</div>

				{error != null && (
					<pre
						role="alert"
						className="mt-4 overflow-x-auto rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-xs whitespace-pre-wrap text-destructive-foreground"
					>
						{error}
					</pre>
				)}
				<ReviewSection />
			</div>
			<ConfirmModal
				open={deleting}
				title={t('settings.context.delete')}
				message={t('settings.common.deleteConfirm', { name: open?.saved ?? '' })}
				confirming={busy}
				onConfirm={() => void remove()}
				onCancel={() => setDeleting(false)}
			/>
		</div>
	);
};
