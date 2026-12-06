// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { IconName } from '@/common/icons';
import { DataModels, TableType } from '@/enums/datasources';
import { t } from '@/lib/i18n';

/**
 * Shared UI metadata for catalog nodes. ``DataModels.TABLE`` and ``TableType.BASE_TABLE`` both key as ``base table``.
 * A getter, so `title` is in the app's language when read rather than at import.
 */
export const catalogNodeInfo: Record<
	DataModels | TableType,
	{ icon: IconName; readonly title: string }
> = {
	[DataModels.DB]: {
		icon: IconName.Database,
		get title() {
			return t('data.node.database');
		},
	},
	[DataModels.SCHEMA]: {
		icon: IconName.Schema,
		get title() {
			return t('data.node.schema');
		},
	},
	[DataModels.TABLE]: {
		icon: IconName.Table,
		get title() {
			return t('data.node.baseTable');
		},
	},
	[DataModels.VIEW]: {
		icon: IconName.View,
		get title() {
			return t('data.node.view');
		},
	},
	[DataModels.MATERIALIZED_VIEW]: {
		icon: IconName.MaterializedView,
		get title() {
			return t('data.node.materializedView');
		},
	},
	[DataModels.COLUMN]: {
		icon: IconName.Column,
		get title() {
			return t('data.node.column');
		},
	},
};
