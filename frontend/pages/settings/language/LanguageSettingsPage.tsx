// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useQuery } from '@tanstack/react-query';

import { uiApi } from '@/api/ui';
import { SettingsLoading } from '@/components/settings/SettingsLoading';
import { en } from '@/lib/i18n/catalog';
import { getLanguage, t, tx } from '@/lib/i18n';

/** A language's name in the app's language, such as `French` or `français`. */
const languageName = (code: string): string =>
	new Intl.DisplayNames([getLanguage()], { type: 'language' }).of(code) ?? code;

// eslint-disable-next-line i18n/no-literal-ui-text -- a heading of an English document
const README_SECTION = 'The UI language';

// What a member types, in ontology.yaml or a terminal.
const CODE = {
	ui: 'ui: {language: <code>}',
	job: 'jobs.translate: <slug>-translate',
	file: 'ontology.yaml',
	translate: '<slug>-translate',
	stop: 'hops app stop <slug>',
	start: 'hops app start <slug>',
};

const Code = ({ children }: { children: string }) => (
	<code className="rounded bg-muted px-1 py-0.5 font-mono text-xs">{children}</code>
);

/** The app's language, which `ontology.yaml` sets, and how to change it. Read-only. */
export const LanguageSettingsPage = () => {
	const { data, error } = useQuery({
		queryKey: ['ui', 'messages'],
		queryFn: uiApi.messages,
		staleTime: 0,
	});
	if (data == null || data.error) {
		return <SettingsLoading error={error ?? (data ? new Error(data.message) : null)} />;
	}
	const translated = Object.keys(data.messages ?? {}).length;
	const missing = data.configured !== 'en' && data.language === 'en';
	return (
		<main className="min-h-0 min-w-0 flex-1 overflow-y-auto bg-background px-5 py-5">
			<div className="w-full max-w-5xl space-y-5">
				<h2 className="text-base font-semibold text-foreground">
					{t('settings.language.title')}
				</h2>
				<div className="space-y-2 rounded-lg border border-border bg-card p-4">
					<h3 className="text-sm font-semibold text-foreground">
						{t('settings.language.current', {
							language: languageName(data.configured),
						})}
					</h3>
					<p className="text-sm text-muted-foreground">
						{missing
							? t('settings.language.missing', {
									language: languageName(data.configured),
								})
							: data.configured === 'en'
								? t('settings.language.english')
								: t('settings.language.translated', {
										count: translated,
										total: Object.keys(en).length,
									})}
					</p>
					<p className="text-sm text-muted-foreground">{t('settings.language.scope')}</p>
				</div>
				<div className="space-y-2 rounded-lg border border-border bg-card p-4">
					<h3 className="text-sm font-semibold text-foreground">
						{t('settings.language.changeTitle')}
					</h3>
					<ol className="list-decimal space-y-1 pl-5 text-sm text-muted-foreground">
						<li>
							{tx('settings.language.changeConfig', {
								ui: <Code>{CODE.ui}</Code>,
								job: <Code>{CODE.job}</Code>,
								file: <Code>{CODE.file}</Code>,
							})}
						</li>
						<li>
							{tx('settings.language.changeRun', {
								job: <Code>{CODE.translate}</Code>,
							})}
						</li>
						<li>
							{tx('settings.language.changeRestart', {
								stop: <Code>{CODE.stop}</Code>,
								start: <Code>{CODE.start}</Code>,
							})}
						</li>
					</ol>
					<p className="text-sm text-muted-foreground">
						{tx('settings.language.readme', { section: <em>{README_SECTION}</em> })}
					</p>
				</div>
			</div>
		</main>
	);
};
