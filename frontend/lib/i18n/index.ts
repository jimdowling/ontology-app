// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

/**
 * The app's own text in its language. Every string a member sees comes from
 * the catalog (`catalog.ts`, English) through `t` or `tx`, called while
 * rendering or acting, never at module load, which runs before the catalog
 * is read. The language is the system's, translated by its translate job,
 * and read once as the app starts (`I18nProvider`).
 */
export type { MessageKey, PluralKey } from './catalog';
export { I18nProvider, loadCatalog, tx, useI18n } from './react';
export {
	LANGUAGES,
	formatNumber,
	getLanguage,
	midSentence,
	setCatalog,
	t,
	type CountParams,
	type Params,
	type TextKey,
} from './translate';
