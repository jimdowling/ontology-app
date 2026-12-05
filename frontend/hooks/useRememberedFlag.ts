// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useCallback, useState } from 'react';

/**
 * A flag the browser remembers under `key`, and its toggle. `fallback`
 * decides it when nothing is stored or storage cannot be read; a choice
 * that cannot be stored lasts until the page is reloaded.
 */
export const useRememberedFlag = (key: string, fallback: () => boolean) => {
	const [value, setValue] = useState(() => {
		try {
			const stored = window.localStorage.getItem(key);
			if (stored === 'true' || stored === 'false') return stored === 'true';
		} catch {
			// The fallback decides.
		}
		return fallback();
	});
	const toggle = useCallback(
		() =>
			setValue((current) => {
				try {
					window.localStorage.setItem(key, String(!current));
				} catch {
					// Kept in memory only.
				}
				return !current;
			}),
		[key],
	);
	return [value, toggle] as const;
};
