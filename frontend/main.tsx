// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { RouterProvider } from 'react-router';

import { QueryProvider } from '@/contexts/QueryProvider';
import { I18nProvider } from '@/lib/i18n';
import { startTheme } from '@/lib/theme';
import { router } from '@/routes';
import '@/styles/globals.css';

startTheme();

createRoot(document.getElementById('root')!).render(
	<StrictMode>
		<QueryProvider>
			<I18nProvider>
				<RouterProvider router={router} />
			</I18nProvider>
		</QueryProvider>
	</StrictMode>,
);
