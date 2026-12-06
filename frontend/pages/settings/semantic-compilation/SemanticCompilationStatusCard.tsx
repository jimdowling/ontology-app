// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { formatDate, formatElapsed } from '@/common/date';
import { Icon, IconName } from '@/common/icons';
import { ProgressBar } from '@/common/ProgressBar';
import { Spinner } from '@/common/Spinner';
import { Size } from '@/enums/button';
import { useNow } from '@/hooks/useNow';
import { t } from '@/lib/i18n';
import type { SemanticCompilationStatus } from '@/types/semanticCompilation';

const lastCompilation = (lastSuccessAt: string | null) =>
	t('settings.semanticCompilation.lastCompilation', {
		date: lastSuccessAt ? formatDate(lastSuccessAt, 'dateTimeZone') : '—',
	});

export const SemanticCompilationStatusCard = ({
	status,
}: {
	status: SemanticCompilationStatus;
}) => {
	const { running, last_success_at: lastSuccessAt, last_failure_at: lastFailureAt } = status;
	// Only set when it's more recent than the last success (see history.py),
	// so a stale failure never outlives the run that fixed it.
	const failed = !running && lastFailureAt !== null;
	// A finished run while the job is running is the previous pass, or this
	// one resolving entities after its outcome: neither has progress to show.
	const run = running && status.run?.finished_at === null ? status.run : null;
	const now = useNow(run !== null);
	const tablesTotal = run?.tables_total ?? 0;
	const tablesDone = run?.tables_done ?? 0;

	return (
		<div className="mb-3 rounded-lg border border-border px-4 py-3">
			<div className="flex items-center justify-between">
				<div className="flex flex-col">
					<span className="text-sm font-medium text-foreground">
						{running && t('settings.semanticCompilation.running')}
						{!running && failed && t('settings.semanticCompilation.failed')}
						{!running && !failed && t('settings.semanticCompilation.ready')}
					</span>
					{run ? (
						<>
							<span className="text-xs text-muted-foreground first-letter:uppercase">
								{run.stage ?? t('settings.semanticCompilation.starting')}
							</span>
							<span className="text-xs text-muted-foreground">
								{t('settings.semanticCompilation.runningFor', {
									elapsed: formatElapsed(now - Date.parse(run.started_at)),
								})}
							</span>
						</>
					) : (
						<span className="text-xs text-muted-foreground">
							{failed
								? t('settings.semanticCompilation.lastAttempt', {
										date: formatDate(lastFailureAt as string, 'dateTimeZone'),
									})
								: lastCompilation(lastSuccessAt)}
						</span>
					)}
				</div>
				{running ? (
					<span title={t('settings.semanticCompilation.runningTitle')}>
						<Spinner className="h-4 w-4 shrink-0 text-primary" />
					</span>
				) : failed ? (
					<span
						className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-destructive/15 text-destructive-foreground"
						title={t('settings.semanticCompilation.failedTitle')}
					>
						<Icon name={IconName.Close} className="h-3 w-3" />
					</span>
				) : (
					<span
						className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-primary/15 text-primary"
						title={t('settings.semanticCompilation.readyTitle')}
					>
						<Icon name={IconName.Check} className="h-3 w-3" />
					</span>
				)}
			</div>
			{tablesTotal > 0 && (
				<ProgressBar
					value={(tablesDone / tablesTotal) * 100}
					label={t('settings.semanticCompilation.tablesProgress', {
						count: tablesTotal,
						done: tablesDone,
					})}
					showValue
					size={Size.SMALL}
					className="mt-3"
					aria-label={t('settings.semanticCompilation.tablesCompiled')}
				/>
			)}
		</div>
	);
};
