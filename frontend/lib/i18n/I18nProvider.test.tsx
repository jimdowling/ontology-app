// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { uiApi } from '@/api/ui';

import { I18nProvider, t } from '.';

it('renders the app in English when its catalog cannot be read', async () => {
	vi.spyOn(uiApi, 'messages').mockResolvedValue({
		message: 'Request failed with status code 403',
		error: true,
		status: 403,
	} as Awaited<ReturnType<typeof uiApi.messages>>);
	render(
		<I18nProvider>
			<p>{t('common.actions.save')}</p>
		</I18nProvider>,
	);
	expect(await screen.findByText('Save')).toBeTruthy();
});
