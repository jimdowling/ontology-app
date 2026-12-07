// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

/** The forms of a plural message, by the categories of `Intl.PluralRules`. */
export type PluralForms = Partial<Record<Intl.LDMLPluralRule, string>> & { other: string };

/** A catalog entry: a text, or the forms of a plural chosen by `count`. */
export type Message = string | PluralForms;

/**
 * `GET api/ui/messages`: the language the app's text is in, the one
 * `ontology.yaml` sets, and the translated catalog, empty for English.
 */
export type UiMessages = {
	language: string;
	configured: string;
	messages: Record<string, Message>;
};
