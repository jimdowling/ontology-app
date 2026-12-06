// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useState } from 'react';
import { Link } from 'react-router';

import { datasources } from '@/api/datasources';
import { explorationApi } from '@/api/exploration';
import { Icon, IconName } from '@/common/icons';
import { Button } from '@/common/Button';
import { Size, ButtonTheme } from '@/enums/button';
import { catalogPathFromFocusId } from '@/lib/data/data-catalog-path';
import type { Column } from '@/types/datasources';
import type { TableExplorationDetails } from '@/types/exploration';
import type { TableColumn } from '@/types/table';
import { SkeletonTable } from '@/common/Skeleton';
import { Table } from '@/common/Table';
import { Text } from '@/common/Text';
import { TextVariant } from '@/enums/text';
import { usePagination } from '@/hooks/usePagination';
import { Modal } from './Modal';
import { t } from '@/lib/i18n';

export type DataDetailsType = 'columns' | 'terms';

/** Minimal data-object reference — decoupled from any specific page's node shape. */
export type DataDetailsModalTarget = {
	id: string;
	name: string;
	databaseId: string;
	schemaId: string;
};

type DataDetailsModalProps = {
	target: DataDetailsModalTarget | null;
	type: DataDetailsType | null;
	onClose: () => void;
};

/** Generic modal for a Table/View's columns or related Terms. */
export const DataDetailsModal = ({ target, type, onClose }: DataDetailsModalProps) => {
	const [columns, setColumns] = useState<Column[]>([]);
	const [details, setDetails] = useState<TableExplorationDetails>({
		terms: [],
		terms_total: 0,
	});
	const [columnsTotal, setColumnsTotal] = useState(0);
	const [loading, setLoading] = useState(false);
	const [error, setError] = useState<string | null>(null);
	// Columns are read a page at a time, so `columns` already holds one page.
	const columnsPage = usePagination({
		totalItems: columnsTotal,
		resetKey: target?.id ?? null,
	});
	const { skip: columnsSkip, pageSize: columnsPageSize } = columnsPage;
	// Terms are read from the server one page at a time.
	const termsPage = usePagination({
		totalItems: details.terms_total,
		resetKey: target?.id ?? null,
	});

	useEffect(() => {
		if (target == null || type !== 'columns') return undefined;
		let cancelled = false;

		const load = async () => {
			setLoading(true);
			setError(null);
			const response = await datasources.getColumnsForTable(target.id, {
				skip: columnsSkip,
				limit: columnsPageSize,
			});
			if (cancelled) return;
			if (response.error) {
				setError(response.message ?? t('common.dataDetails.columnsLoadFailed'));
			} else {
				setColumns(response.data ?? []);
				setColumnsTotal(response.total ?? 0);
			}
			setLoading(false);
		};

		void load();
		return () => {
			cancelled = true;
		};
	}, [target, type, columnsSkip, columnsPageSize]);

	useEffect(() => {
		if (target == null || type == null || type === 'columns') return undefined;
		let cancelled = false;

		const load = async () => {
			setLoading(true);
			setError(null);
			const response = await explorationApi.getTableExplorationDetails(target.id, {
				skip: termsPage.skip,
				limit: termsPage.pageSize,
			});
			if (cancelled) return;
			if (response.error) {
				setError(response.message ?? t('common.dataDetails.detailsLoadFailed'));
			} else {
				setDetails(response.data);
			}
			setLoading(false);
		};

		void load();
		return () => {
			cancelled = true;
		};
	}, [type, target, termsPage.skip, termsPage.pageSize]);

	const isColumns = type === 'columns';

	const tableColumns: TableColumn<Column>[] = [
		{
			key: 'column',
			header: t('common.fields.name'),
			cell: (row) => row.column_name,
			title: (row) => row.column_name,
			truncate: true,
		},
		{
			key: 'link',
			header: '',
			width: 'w-10',
			cell: (row) =>
				target != null ? (
					<Link
						to={catalogPathFromFocusId(
							`${target.databaseId}|${target.schemaId}|${target.id}|${row.id}`,
						)}
						className="flex h-6 w-6 items-center justify-center rounded text-muted-foreground transition-colors hover:bg-muted hover:text-primary"
						aria-label={t('common.dataDetails.openColumnInData', {
							column: row.column_name,
						})}
						title={t('common.dataDetails.openColumnInData', {
							column: row.column_name,
						})}
					>
						<Icon name={IconName.ExternalLink} className="h-3.5 w-3.5" />
					</Link>
				) : null,
		},
	];

	const termTableColumns: TableColumn<TableExplorationDetails['terms'][number]>[] = [
		{ key: 'name', header: t('common.fields.name'), width: 'w-48', cell: (row) => row.name },
		{
			key: 'description',
			header: t('common.fields.description'),
			cell: (row) => row.description || t('common.dataDetails.noDescription'),
			title: (row) => row.description ?? '',
			truncate: true,
		},
		{
			key: 'link',
			header: '',
			width: 'w-10',
			cell: (row) => (
				<Link
					to={`/terms?focus=${encodeURIComponent(row.id)}`}
					className="flex h-6 w-6 items-center justify-center rounded text-muted-foreground transition-colors hover:bg-muted hover:text-primary"
					aria-label={t('common.dataDetails.openTerm', { term: row.name })}
					title={t('common.dataDetails.openTerm', { term: row.name })}
				>
					<Icon name={IconName.ExternalLink} className="h-3.5 w-3.5" />
				</Link>
			),
		},
	];

	const renderTable = () => {
		if (type === 'columns') {
			return (
				<Table
					columns={tableColumns}
					rows={columns}
					rowKey={(row) => row.id}
					pagination={columnsPage.pagination}
					containerClassName="overflow-hidden rounded-lg border border-border"
					emptyMessage={t('common.dataDetails.noColumns')}
				/>
			);
		}

		return (
			<Table
				columns={termTableColumns}
				rows={details.terms}
				rowKey={(row) => row.id}
				pagination={termsPage.pagination}
				containerClassName="overflow-hidden rounded-lg border border-border"
				emptyMessage={t('common.dataDetails.noTerms')}
			/>
		);
	};

	const renderSkeleton = () =>
		type === 'columns' ? (
			<SkeletonTable columns={tableColumns.length} rows={columnsPage.pageRowCount} />
		) : (
			<SkeletonTable columns={termTableColumns.length} rows={termsPage.pageRowCount} />
		);

	return (
		<Modal open={target != null && type != null} onClose={onClose} className="w-full max-w-4xl">
			<header className="flex items-center justify-between gap-3 border-b border-border px-4 pt-4 pb-3">
				<div className="flex min-w-0 items-center gap-2">
					<Icon
						name={type === 'columns' ? IconName.Column : IconName.Terms}
						className="size-4 shrink-0 text-muted-foreground"
					/>
					<Text as="h2" variant={TextVariant.Heading}>
						{isColumns
							? t('common.dataDetails.columnsHeading', { name: target?.name ?? '' })
							: t('common.dataDetails.termsHeading', { name: target?.name ?? '' })}
					</Text>
				</div>
				<Button
					theme={ButtonTheme.IconNeutral}
					size={Size.SMALL}
					iconOnly
					type="button"
					onClick={onClose}
					aria-label={
						isColumns
							? t('common.dataDetails.closeColumns')
							: t('common.dataDetails.closeTerms')
					}
				>
					<Icon name={IconName.Close} className="h-4 w-4" />
				</Button>
			</header>
			<div className="max-h-[70dvh] overflow-y-auto p-5">
				{loading ? (
					<div
						role="status"
						aria-label={
							isColumns
								? t('common.dataDetails.loadingColumns')
								: t('common.dataDetails.loadingTerms')
						}
					>
						{renderSkeleton()}
					</div>
				) : error != null ? (
					<p className="text-sm text-destructive-foreground">{error}</p>
				) : (
					renderTable()
				)}
			</div>
		</Modal>
	);
};
