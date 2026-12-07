// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { SkeletonRows } from '@/common/Skeleton';
import { t } from '@/lib/i18n';

/** Placeholder for a settings form whose stored values have not arrived. */
export const SettingsLoading = ({ error }: { error: Error | null }) => (
	<div className="h-full overflow-auto p-6">
		<div className="w-full max-w-5xl">
			{error == null ? (
				<SkeletonRows rows={3} />
			) : (
				<p className="text-sm text-destructive-foreground">
					{t('common.settings.loadFailed', { error: error.message })}
				</p>
			)}
		</div>
	</div>
);
