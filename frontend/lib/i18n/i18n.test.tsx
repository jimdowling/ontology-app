// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { uiApi } from '@/api/ui';
import { formatDate, formatElapsed } from '@/common/date';
import type { Message } from '@/types/ui';

import { formatNumber, getLanguage, midSentence, setCatalog, t } from './translate';
import { I18nProvider, tx, useI18n } from './react';

const FILES = 'documents.count.files';

afterEach(() => {
	cleanup();
	setCatalog('en', {});
	vi.restoreAllMocks();
});

describe('t', () => {
	it('fills each placeholder, and leaves one without a value as written', () => {
		expect(t('common.topBar.appInProject', { app: 'orders', project: 'wwi' })).toBe(
			'App orders in project wwi',
		);
		expect(t('common.topBar.appInProject', { app: 'orders' })).toBe(
			'App orders in project {project}',
		);
		expect(t('common.actions.cancel')).toBe('Cancel');
	});

	it('agrees the English noun with its count', () => {
		expect(t(FILES, { count: 1 })).toBe('1 file');
		expect(t(FILES, { count: 0 })).toBe('0 files');
		expect(t(FILES, { count: 12_000 })).toBe('12,000 files');
	});

	it.each<[string, Message, [number, string][]]>([
		[
			'fr',
			{ one: '{count} fichier', many: '{count} de fichiers', other: '{count} fichiers' },
			[
				[0, '0 fichier'],
				[1, '1 fichier'],
				[2, '2 fichiers'],
				[1_000_000, '1 000 000 de fichiers'],
			],
		],
		[
			'es',
			{ one: '{count} archivo', many: '{count} de archivos', other: '{count} archivos' },
			[
				[1, '1 archivo'],
				[2, '2 archivos'],
				[1_000_000, '1.000.000 de archivos'],
			],
		],
		[
			'de',
			{ one: '{count} Datei', other: '{count} Dateien' },
			[
				[1, '1 Datei'],
				[0, '0 Dateien'],
				[1_000_000, '1.000.000 Dateien'],
			],
		],
		[
			'it',
			{ one: '{count} file', many: '{count} di file', other: '{count} file' },
			[
				[1, '1 file'],
				[3, '3 file'],
				[1_000_000, '1.000.000 di file'],
			],
		],
	])('chooses the plural form %s needs for a count', (language, forms, counts) => {
		setCatalog(language, { [FILES]: forms });
		for (const [count, text] of counts) expect(t(FILES, { count })).toBe(text);
	});

	it('falls back to English for a key the catalog lacks or holds in another shape', () => {
		setCatalog('fr', {
			'common.actions.save': 'Enregistrer',
			'common.actions.cancel': { one: 'Annuler', other: 'Annuler' },
			[FILES]: 'fichiers',
		});
		expect(t('common.actions.save')).toBe('Enregistrer');
		expect(t('common.actions.delete')).toBe('Delete');
		expect(t('common.actions.cancel')).toBe('Cancel');
		expect(t(FILES, { count: 2 })).toBe('2 files');
	});

	it('takes a malformed language as English', () => {
		setCatalog('not a language', { 'common.actions.save': 'Enregistrer' });
		expect(getLanguage()).toBe('en');
		expect(t('common.actions.save')).toBe('Save');
		expect(document.documentElement.lang).toBe('en');
	});

	it('writes numbers as the language writes them', () => {
		setCatalog('de', {});
		expect(formatNumber(1234567.5)).toBe('1.234.567,5');
		expect(t('common.locked.retryIn', { seconds: 1500 })).toBe(
			'The ontology is being updated by a job; try again in 1.500 s.',
		);
		expect(formatNumber(0.25, { style: 'percent' })).toBe('25\u00a0%');
		expect(document.documentElement.lang).toBe('de');
	});

	it('writes dates as the language writes them', () => {
		const day = Date.UTC(2026, 11, 6, 12);
		expect(formatDate(day)).toBe('Dec 6, 2026');
		setCatalog('fr', {});
		expect(formatDate(day)).toBe('6 déc. 2026');
		setCatalog('it', {});
		expect(formatDate(day)).toBe('6 dic 2026');
		expect(formatDate('not a date')).toBe('not a date');
	});

	it('writes a duration with the catalog of the language', () => {
		setCatalog('fr', { 'common.elapsed.minutes': '{minutes} min {seconds} s' });
		expect(formatElapsed(192_000)).toBe('3 min 12 s');
		expect(formatElapsed(-5)).toBe('0s');
	});

	it('lower-cases a label inside a sentence, but in German', () => {
		expect(midSentence('Term')).toBe('term');
		setCatalog('de', {});
		expect(midSentence('Begriff')).toBe('Begriff');
	});
});

describe('tx', () => {
	it('puts elements in place of their placeholders, in the language word order', () => {
		setCatalog('fr', { 'common.topBar.appInProject': 'Projet {project}, application {app}' });
		render(
			<p data-testid="line">
				{tx('common.topBar.appInProject', { app: <b>orders</b>, project: 'wwi' })}
			</p>,
		);
		const line = screen.getByTestId('line');
		expect(line.textContent).toBe('Projet wwi, application orders');
		expect(line.querySelector('b')?.textContent).toBe('orders');
	});
});

describe('I18nProvider', () => {
	const Line = () => {
		const { t: translate, language } = useI18n();
		return <p>{`${language}: ${translate('common.actions.save')}`}</p>;
	};

	it('renders the app once the catalog is read, in its language', async () => {
		let answer: (value: Awaited<ReturnType<typeof uiApi.messages>>) => void = () => {};
		vi.spyOn(uiApi, 'messages').mockReturnValue(
			new Promise((resolve) => {
				answer = resolve;
			}),
		);
		const { container } = render(
			<I18nProvider>
				<Line />
			</I18nProvider>,
		);
		expect(container.textContent).toBe('');
		await act(async () => {
			answer({
				language: 'fr',
				configured: 'fr',
				messages: { 'common.actions.save': 'Enregistrer' },
			});
		});
		expect(screen.getByText('fr: Enregistrer')).toBeTruthy();
		expect(document.documentElement.lang).toBe('fr');
	});

	it('re-renders a component that reads the catalog through useI18n', () => {
		render(<Line />);
		expect(screen.getByText('en: Save')).toBeTruthy();
		act(() => setCatalog('es', { 'common.actions.save': 'Guardar' }));
		expect(screen.getByText('es: Guardar')).toBeTruthy();
	});
});
