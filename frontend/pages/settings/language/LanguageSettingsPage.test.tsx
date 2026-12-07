// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { uiApi } from '@/api/ui';
import { setCatalog } from '@/lib/i18n';
import { ADMIN, renderWithMe } from '@/test/renderWithMe';
import type { UiMessages } from '@/types/ui';

import { LanguageSettingsPage } from './LanguageSettingsPage';

const FRENCH = {
	'settings.language.title': 'Langue',
	'settings.language.current': "Le texte de l'application est en {language}",
	'settings.language.translated': {
		one: '{count} texte sur {total} est traduit par le LLM du système.',
		many: '{count} de textes sur {total} sont traduits par le LLM du système.',
		other: '{count} textes sur {total} sont traduits par le LLM du système.',
	},
};

const answer = (found: UiMessages) => vi.spyOn(uiApi, 'messages').mockResolvedValue(found);

afterEach(() => {
	cleanup();
	setCatalog('en', {});
	vi.restoreAllMocks();
});

describe('LanguageSettingsPage', () => {
	it('is in French with a French catalog, and English for a key it lacks', async () => {
		setCatalog('fr', FRENCH);
		answer({ language: 'fr', configured: 'fr', messages: FRENCH });
		renderWithMe(<LanguageSettingsPage />, ADMIN);

		expect(await screen.findByText('Langue')).toBeTruthy();
		expect(screen.getByText("Le texte de l'application est en français")).toBeTruthy();
		expect(screen.getByText(/^3 textes sur [\d\s]+ sont traduits par le LLM/)).toBeTruthy();
		expect(screen.getByText('Change the language')).toBeTruthy();
	});

	it('says the app ships English when ontology.yaml sets no language', async () => {
		answer({ language: 'en', configured: 'en', messages: {} });
		renderWithMe(<LanguageSettingsPage />, ADMIN);

		expect(await screen.findByText("The app's text is in English")).toBeTruthy();
		expect(screen.getByText('The app ships its text in English.')).toBeTruthy();
		expect(screen.getByText('hops app stop <slug>')).toBeTruthy();
	});

	it('says a language set without its translation shows English', async () => {
		answer({ language: 'en', configured: 'de', messages: {} });
		renderWithMe(<LanguageSettingsPage />, ADMIN);

		expect(await screen.findByText("The app's text is in German")).toBeTruthy();
		expect(
			screen.getByText(/Its translation is missing, so the app shows English/),
		).toBeTruthy();
	});
});
