// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { Fragment, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';

import { uiApi } from '@/api/ui';

import type { MessageKey, PluralKey } from './catalog';
import {
	catalogVersion,
	formatNumber,
	formatParam,
	getLanguage,
	resolve,
	setCatalog,
	subscribe,
	t,
	type TextKey,
} from './translate';

type NodeParams = Record<string, ReactNode>;

const PART = /(\{\w+\})/;

/**
 * `t` for a sentence with elements in it, such as a link or a code span:
 * each `{name}` becomes `params[name]`, so the sentence stays one message
 * whose word order the language decides.
 */
export function tx(key: PluralKey, params: NodeParams & { count: number }): ReactNode;
export function tx(key: TextKey, params: NodeParams): ReactNode;
export function tx(key: MessageKey, params: NodeParams): ReactNode {
	const count = params.count;
	const text = resolve(key, typeof count === 'number' ? count : undefined);
	return text.split(PART).map((part, index) => {
		const name = /^\{(\w+)\}$/.exec(part)?.[1];
		if (name == null || !(name in params)) return part;
		const value = params[name];
		return (
			<Fragment key={index}>
				{typeof value === 'number' || typeof value === 'string'
					? formatParam(value)
					: value}
			</Fragment>
		);
	});
}

/** The catalog's functions, for a component that renders again when the catalog changes. */
export const useI18n = () => {
	useSyncExternalStore(subscribe, catalogVersion);
	return { language: getLanguage(), t, tx, formatNumber };
};

let loading: Promise<void> | undefined;

/** Reads the app's catalog once; any failure leaves the app in English. */
export const loadCatalog = (): Promise<void> => {
	loading ??= uiApi
		.messages()
		.then((response) => {
			if (!response.error && response.messages)
				setCatalog(response.language, response.messages);
		})
		.catch(() => undefined);
	return loading;
};

/** Renders the app once its catalog is read, so its first page is in its language. */
export const I18nProvider = ({ children }: { children: ReactNode }) => {
	const [ready, setReady] = useState(false);
	useEffect(() => {
		let live = true;
		void loadCatalog().then(() => {
			if (live) setReady(true);
		});
		return () => {
			live = false;
		};
	}, []);
	return ready ? children : null;
};
