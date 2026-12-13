// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useRouteError } from 'react-router';

import { Button } from '@/common/Button';
import { ButtonTheme, Size } from '@/enums/button';
import { t } from '@/lib/i18n';

// What Chrome, Firefox and Safari say when a page's code, loaded on first visit, cannot be fetched.
const PAGE_CODE_NOT_FETCHED =
	/dynamically imported module|importing a module script failed|module script/i;

/** Whether `error` is a page's code that could not be fetched, as after the app was rebuilt or stopped. */
export const isStalePage = (error: unknown): boolean =>
	error instanceof Error && PAGE_CODE_NOT_FETCHED.test(error.message);

/**
 * Shown in the page's place when it fails to render. A tab opened before the app was updated asks
 * for page code the app no longer serves: that case says so and offers a reload, which fetches the
 * app as it is now; any other failure shows its message.
 */
export const PageError = () => {
	const error = useRouteError();
	const stale = isStalePage(error);
	return (
		<div role="alert" className="mx-auto max-w-lg space-y-3 px-5 py-10 text-sm">
			<h2 className="text-base font-semibold text-foreground">
				{t(stale ? 'common.pageError.staleTitle' : 'common.pageError.title')}
			</h2>
			<p className="wrap-anywhere text-muted-foreground">
				{stale
					? t('common.pageError.staleDetail')
					: error instanceof Error
						? error.message
						: String(error)}
			</p>
			<Button
				theme={ButtonTheme.Outline}
				size={Size.SMALL}
				type="button"
				onClick={() => window.location.reload()}
			>
				{t('common.pageError.reload')}
			</Button>
		</div>
	);
};
