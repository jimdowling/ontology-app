// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

// Relative imports: vite.config.ts imports this module to export the catalog,
// and the config is bundled without the `@` alias.
import analysis from './en/analysis.json' with { type: 'json' };
import analytics from './en/analytics.json' with { type: 'json' };
import chart from './en/chart.json' with { type: 'json' };
import chat from './en/chat.json' with { type: 'json' };
import common from './en/common.json' with { type: 'json' };
import dashboard from './en/dashboard.json' with { type: 'json' };
import data from './en/data.json' with { type: 'json' };
import discovery from './en/discovery.json' with { type: 'json' };
import documents from './en/documents.json' with { type: 'json' };
import exploration from './en/exploration.json' with { type: 'json' };
import settings from './en/settings.json' with { type: 'json' };
import terms from './en/terms.json' with { type: 'json' };

/** Each file of `en/`, by its name, which starts every key it holds. */
export const NAMESPACES = {
	analysis,
	analytics,
	chart,
	chat,
	common,
	dashboard,
	data,
	discovery,
	documents,
	exploration,
	settings,
	terms,
};

/**
 * The English catalog, the source of truth of the app's own text, bundled.
 * The build exports it as `i18n/en.json` beside the UI, which the translate
 * job translates and `GET api/ui/messages` checks a translation against.
 */
export const en = {
	...analysis,
	...analytics,
	...chart,
	...chat,
	...common,
	...dashboard,
	...data,
	...discovery,
	...documents,
	...exploration,
	...settings,
	...terms,
};

export type Catalog = typeof en;
export type MessageKey = keyof Catalog;
/** The keys whose entry is a plural, which `t` must be given a `count` for. */
export type PluralKey = {
	[K in MessageKey]: Catalog[K] extends string ? never : K;
}[MessageKey];
