// SPDX-FileCopyrightText: Copyright (c) 2025-2026, NVIDIA CORPORATION & AFFILIATES. All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type { FC } from 'react';
import { ChevronDown, ChevronUp, Download } from '@/adapters/ui/icons';
import { t } from '@/lib/i18n';
import { downloadCsv } from './export-csv';
import type { ChartSpec } from './types';

/** Per-chart actions: reveal the underlying rows, or export them as CSV. Without `onToggleData`, export only. */
export const ChartToolbar: FC<{
	spec: ChartSpec;
	dataOpen: boolean;
	dataId: string;
	onToggleData?: () => void;
}> = ({ spec, dataOpen, dataId, onToggleData }) => (
	<div className="result-chart-toolbar">
		{onToggleData && (
			<button
				type="button"
				className="result-chart-tool"
				aria-expanded={dataOpen}
				aria-controls={dataOpen ? dataId : undefined}
				onClick={onToggleData}
			>
				{dataOpen ? (
					<ChevronUp className="h-3.5 w-3.5" />
				) : (
					<ChevronDown className="h-3.5 w-3.5" />
				)}
				{dataOpen ? t('chart.toolbar.hideData') : t('chart.toolbar.showData')}
			</button>
		)}
		<button
			type="button"
			className="result-chart-tool"
			title={t('chart.toolbar.downloadCsv')}
			onClick={() => downloadCsv(spec)}
		>
			<Download className="h-3.5 w-3.5" />
			{t('chart.toolbar.csv')}
		</button>
	</div>
);
