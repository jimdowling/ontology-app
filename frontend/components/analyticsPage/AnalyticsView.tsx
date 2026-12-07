// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useState } from 'react';

import { Button } from '@/common/Button';
import { EmptyState } from '@/common/EmptyState';
import { Size, ButtonTheme } from '@/enums/button';
import { ToastVariant } from '@/enums/toast';
import { Icon, IconName } from '@/common/icons';
import { PageHeader } from '@/common/PageHeader';
import { SkeletonTable } from '@/common/Skeleton';
import { Table } from '@/common/Table';
import { Toast } from '@/common/Toast';
import { analyticsApi } from '@/api/analytics';
import { formatDate, monthStamp } from '@/common/date';
import { usePagination } from '@/hooks/usePagination';
import { t } from '@/lib/i18n';
import type { ConversationAnalytics } from '@/types/analytics';
import type { TableColumn } from '@/types/table';

const csvHeaders = () => [
	t('analytics.columns.timestamp'),
	t('analytics.columns.user'),
	t('analytics.columns.source'),
	t('analytics.columns.question'),
	t('analytics.columns.reasoning'),
	t('analytics.columns.sql'),
];
const escapeCsv = (value: string) => `"${value.replace(/"/g, '""')}"`;

const columns = (): TableColumn<ConversationAnalytics>[] => [
	{
		key: 'question_timestamp',
		header: t('analytics.columns.timestamp'),
		width: 'w-44',
		nowrap: true,
		className: 'text-foreground',
		cell: (row) => formatDate(row.question_timestamp),
	},
	{
		key: 'user',
		header: t('analytics.columns.user'),
		width: 'w-40',
		nowrap: true,
		truncate: true,
		className: 'text-foreground',
		cell: (row) => row.username,
		title: (row) => row.username,
	},
	{
		key: 'source',
		header: t('analytics.columns.source'),
		width: 'w-24',
		nowrap: true,
		className: 'text-foreground uppercase',
		cell: (row) => row.source ?? '—',
		title: (row) => row.source ?? '',
	},
	{
		key: 'question',
		header: t('analytics.columns.question'),
		truncate: true,
		className: 'text-foreground',
		cell: (row) => row.question,
		title: (row) => row.question ?? '',
	},
	{
		key: 'response',
		header: t('analytics.columns.reasoning'),
		truncate: true,
		className: 'text-foreground',
		cell: (row) => row.response,
		title: (row) => row.response ?? '',
	},
	{
		key: 'sql',
		header: t('analytics.columns.sql'),
		truncate: true,
		cell: (row) => row.sql,
		title: (row) => row.sql ?? '',
	},
];

export const AnalyticsView = () => {
	const [rows, setRows] = useState<ConversationAnalytics[]>([]);
	const [total, setTotal] = useState(0);
	const [loading, setLoading] = useState(true);
	const [downloading, setDownloading] = useState(false);
	const [error, setError] = useState<string | null>(null);
	// Kept apart from `error`: the table below only renders while `error` is
	// null, so a failed export must not take the rows already on screen with it.
	const [downloadError, setDownloadError] = useState<string | null>(null);
	const { skip, pageSize, pagination } = usePagination({ totalItems: total });

	useEffect(() => {
		let cancelled = false;

		(async () => {
			setLoading(true);
			const res = await analyticsApi.list({ skip, limit: pageSize });
			if (cancelled) return;
			if (res.error) {
				// The page already on screen is left alone: dropping the total
				// would collapse the pager to page one and send the request for
				// it, so a single failed request would cost two.
				setError(res.message ?? t('analytics.errors.loadFailed'));
			} else {
				setError(null);
				setRows(res.data ?? []);
				setTotal(res.total);
			}
			setLoading(false);
		})();

		return () => {
			cancelled = true;
		};
	}, [skip, pageSize]);

	const downloadRows = (analytics: ConversationAnalytics[]) => {
		const lines = [
			csvHeaders().map(escapeCsv).join(','),
			...analytics.map((row) =>
				[
					formatDate(row.question_timestamp),
					row.username,
					row.source ?? '',
					row.question ?? '',
					row.response ?? '',
					row.sql ?? '',
				]
					.map(escapeCsv)
					.join(','),
			),
		];
		const csv = lines.join('\r\n');

		const blob = new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8;' });
		const url = URL.createObjectURL(blob);
		const filename = `ontology-analytics-${monthStamp(Date.now())}.csv`;
		const anchor = document.createElement('a');
		anchor.href = url;
		anchor.download = filename;
		document.body.appendChild(anchor);
		anchor.click();
		anchor.remove();
		URL.revokeObjectURL(url);
	};

	const handleDownload = async () => {
		setDownloading(true);
		setDownloadError(null);
		const res = await analyticsApi.list();
		setDownloading(false);
		if (res.error) {
			setDownloadError(res.message ?? t('analytics.errors.downloadFailed'));
			return;
		}
		downloadRows(res.data ?? []);
	};

	return (
		<div className="flex h-full w-full flex-col bg-background">
			<PageHeader
				title={t('analytics.page.title')}
				icon={IconName.ChartLine}
				description={t('analytics.page.description')}
				actions={
					<Button
						theme={ButtonTheme.Secondary}
						size={Size.REGULAR}
						type="button"
						onClick={handleDownload}
						loading={downloading}
						disabled={total === 0}
					>
						<Icon name={IconName.Download} />
						{t('analytics.page.downloadCsv')}
					</Button>
				}
			/>

			<div className="flex-1 overflow-y-auto px-6 py-6">
				{loading && (
					<div role="status" aria-label={t('analytics.page.loading')}>
						<SkeletonTable columns={6} rows={10} />
					</div>
				)}

				{!loading && error == null && total === 0 && (
					<EmptyState
						icon={IconName.ChartLine}
						title={t('analytics.empty.title')}
						description={t('analytics.empty.description')}
					/>
				)}

				{!loading && error == null && rows.length > 0 && (
					<Table
						columns={columns()}
						rows={rows}
						rowKey={(row) => row.id}
						pagination={pagination}
					/>
				)}
			</div>

			<Toast
				open={error !== null}
				message={error ?? ''}
				title={t('analytics.errors.loadTitle')}
				variant={ToastVariant.Error}
				onClose={() => setError(null)}
			/>

			<Toast
				open={downloadError !== null}
				message={downloadError ?? ''}
				title={t('analytics.errors.downloadTitle')}
				variant={ToastVariant.Error}
				onClose={() => setDownloadError(null)}
			/>
		</div>
	);
};
