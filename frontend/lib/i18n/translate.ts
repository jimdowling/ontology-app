// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { en, type MessageKey, type PluralKey } from './catalog';
import type { Message, PluralForms } from '@/types/ui';

export type TextKey = Exclude<MessageKey, PluralKey>;
/**
 * Values for a message's `{name}` placeholders. A number is written as the
 * language writes numbers, `1,200` or `1 200`; pass an identifier, a version
 * or a year as a string.
 */
export type Params = Record<string, string | number>;
export type CountParams = Params & { count: number };

/** The languages the translate job writes a catalog for, English first. */
export const LANGUAGES = ['en', 'fr', 'es', 'de', 'it'] as const;

const PLACEHOLDER = /\{(\w+)\}/g;

let language = 'en';
let translated: Record<string, Message> = {};
let pluralRules = new Intl.PluralRules('en');
let numbers = new Intl.NumberFormat('en');
let version = 0;
const listeners = new Set<() => void>();

const isForms = (value: unknown): value is PluralForms =>
	value != null && typeof value === 'object' && typeof (value as PluralForms).other === 'string';

/**
 * Make `messages` the catalog `t` reads, in `code`'s language: English for
 * any key it lacks or holds in another shape than English does. An unknown
 * or malformed `code` is English.
 */
export const setCatalog = (code: string, messages: Record<string, Message>) => {
	try {
		pluralRules = new Intl.PluralRules(code);
		numbers = new Intl.NumberFormat(code);
		language = code;
		translated = messages;
	} catch {
		pluralRules = new Intl.PluralRules('en');
		numbers = new Intl.NumberFormat('en');
		language = 'en';
		translated = {};
	}
	if (typeof document !== 'undefined') document.documentElement.lang = language;
	version += 1;
	listeners.forEach((listener) => listener());
};

/** The language the app's text is in, a code of `LANGUAGES`. */
export const getLanguage = (): string => language;

export const subscribe = (listener: () => void) => {
	listeners.add(listener);
	return () => {
		listeners.delete(listener);
	};
};

export const catalogVersion = (): number => version;

const message = (key: MessageKey): Message => {
	const english = en[key] as Message;
	const own = translated[key];
	if (typeof english === 'string') return typeof own === 'string' ? own : english;
	return isForms(own) ? own : english;
};

/** The text of `key`, its plural form chosen by `count`, placeholders unfilled. */
export const resolve = (key: MessageKey, count?: number): string => {
	const found = message(key);
	if (typeof found === 'string') return found;
	return found[pluralRules.select(count ?? 0)] ?? found.other;
};

export const formatNumber = (value: number, options?: Intl.NumberFormatOptions): string =>
	options ? new Intl.NumberFormat(language, options).format(value) : numbers.format(value);

export const formatParam = (value: string | number): string =>
	typeof value === 'number' ? numbers.format(value) : value;

/**
 * A label, such as a kind's, as it reads inside a sentence: lower case, but
 * in German, whose nouns keep their capital.
 */
export const midSentence = (label: string): string =>
	language === 'de' ? label : label.toLowerCase();

/**
 * The text of `key` in the app's language, with its placeholders filled from
 * `params`; a placeholder without a value is left as written. A plural key
 * takes the form `params.count` asks for in the language.
 */
export function t(key: PluralKey, params: CountParams): string;
export function t(key: TextKey, params?: Params): string;
export function t(key: MessageKey, params?: Params): string {
	const count = params?.count;
	const text = resolve(key, typeof count === 'number' ? count : undefined);
	if (!params) return text;
	return text.replace(PLACEHOLDER, (whole, name: string) =>
		name in params ? formatParam(params[name]) : whole,
	);
}
