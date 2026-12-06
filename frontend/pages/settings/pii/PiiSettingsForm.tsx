// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { piiDetectionApi } from '@/api/settings';
import { Toast } from '@/common/Toast';
import { Toggle } from '@/common/Toggle';
import { ToastVariant } from '@/enums/toast';
import { t } from '@/lib/i18n';

export const PiiSettingsForm = ({ initialEnabled }: { initialEnabled: boolean }) => {
	// Updated optimistically and rolled back if the save fails.
	const [enabled, setEnabled] = useState(initialEnabled);
	const [saving, setSaving] = useState(false);
	const [error, setError] = useState<string | null>(null);
	const [message, setMessage] = useState<string | null>(null);

	const handleToggle = async (next: boolean) => {
		if (saving || next === enabled) return;
		setSaving(true);
		setError(null);
		setMessage(null);
		setEnabled(next);

		try {
			const result = await piiDetectionApi.setEnabled(next);
			setEnabled(result.enabled);
			setMessage(
				result.enabled ? t('settings.pii.enabledToast') : t('settings.pii.disabledToast'),
			);
		} catch {
			setEnabled(!next); // roll back the optimistic update
			setError(t('settings.pii.updateFailed'));
		} finally {
			setSaving(false);
		}
	};

	return (
		<div className="h-full overflow-auto p-6">
			<div className="w-full max-w-5xl">
				<h2 className="mb-1 text-base font-semibold text-foreground">
					{t('settings.pii.title')}
				</h2>
				<p className="mb-4 text-sm text-muted-foreground">{t('settings.pii.intro')}</p>

				<div className="flex items-center justify-between rounded-lg border border-border px-4 py-3">
					<div className="flex flex-col pr-4">
						<span className="text-sm font-medium text-foreground">
							{t('settings.pii.detection')}
						</span>
						<span className="text-xs text-muted-foreground">
							{enabled ? t('settings.pii.on') : t('settings.pii.off')}
						</span>
					</div>
					<Toggle
						checked={enabled}
						aria-label={t('settings.pii.detection')}
						disabled={saving}
						onChange={handleToggle}
					/>
				</div>
			</div>

			<Toast
				open={error !== null}
				message={error ?? ''}
				variant={ToastVariant.Error}
				onClose={() => setError(null)}
			/>
			<Toast
				open={message !== null}
				message={message ?? ''}
				variant={ToastVariant.Success}
				onClose={() => setMessage(null)}
			/>
		</div>
	);
};
