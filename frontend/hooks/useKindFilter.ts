// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router';

import { KindFilter } from '@/enums/documents';

export const KIND_FILTER_KEY = 'ontology.documents.kind';

const parse = (value: string | null): KindFilter | null =>
	Object.values(KindFilter).includes(value as KindFilter) ? (value as KindFilter) : null;

const stored = (): KindFilter | null => {
	try {
		return parse(window.localStorage.getItem(KIND_FILTER_KEY));
	} catch {
		return null;
	}
};

const store = (filter: KindFilter) => {
	try {
		window.localStorage.setItem(KIND_FILTER_KEY, filter);
	} catch {
		// Kept in memory only.
	}
};

/**
 * The kind filter of the documents views and its setter. The browser
 * remembers the last one chosen or opened by a link. With `inUrl`, it is
 * the URL's `kind` too: a URL that names none is given the remembered one,
 * so a link carries it; the setter's `change` edits the URL's other
 * parameters in the same navigation.
 */
export const useKindFilter = ({ inUrl }: { inUrl: boolean }) => {
	const [searchParams, setSearchParams] = useSearchParams();
	const [remembered, setRemembered] = useState<KindFilter>(() => stored() ?? KindFilter.All);
	const fromUrl = inUrl ? parse(searchParams.get('kind')) : null;

	useEffect(() => {
		if (!inUrl) return;
		if (fromUrl != null) store(fromUrl);
		else
			setSearchParams(
				(current) => {
					const next = new URLSearchParams(current);
					next.set('kind', remembered);
					return next;
				},
				{ replace: true },
			);
	}, [inUrl, fromUrl, remembered, setSearchParams]);

	const choose = useCallback(
		(next: KindFilter, change?: (params: URLSearchParams) => void) => {
			store(next);
			setRemembered(next);
			if (inUrl)
				setSearchParams(
					(current) => {
						const params = new URLSearchParams(current);
						params.set('kind', next);
						change?.(params);
						return params;
					},
					{ replace: true },
				);
		},
		[inUrl, setSearchParams],
	);

	return [fromUrl ?? remembered, choose] as const;
};
