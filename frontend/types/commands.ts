// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

/** An object an operation acts on: a node by its label, or a relationship by its type. */
export type CommandTarget = { label: string; id: string; name: string };

/** One operation of a preview, as the chat shows it. */
export type PlannedOperation = {
	op: string;
	summary: string;
	relation: string | null;
	targets: CommandTarget[];
	process: string | null;
	position: number | null;
	text: string | null;
	/** Objects it changes. */
	count: number;
};

/**
 * `POST commands/interpret`: the chat's answer and the operations it proposes, none when it cannot.
 * `preview` is what Apply sends, `null` without operations; the app holds it for 15 minutes.
 */
export type CommandPreview = {
	answer: string;
	preview: string | null;
	operations: PlannedOperation[];
	/** Objects changed in all, each once. */
	count: number;
};

export type CommandSkipped = { summary: string; reason: string };

/** `POST commands/apply`: the summaries of the operations written, and those skipped with why. */
export type CommandOutcome = { data: { done: string[]; skipped: CommandSkipped[] } };
