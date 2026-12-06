// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type { AnalysisState, SuggestionPublication } from '@/enums/analysis';
import type { AnswerSources } from '@/types/answerSources';

/** The semantic-layer query a suggested analysis is answered by. */
export type StructuredQuery = {
	/** The catalog database it was asked of. */
	database: string;
	/** Its saved query in that database's semantic project. */
	name: string;
	question: string;
	metrics: string[];
	group_by: string[];
	where: string[];
	/** A leading `-` sorts descending. */
	order_by: string[];
	limit: number | null;
	why: string | null;
	/** `model` or `query_history`. */
	source: string;
	model: string | null;
};

/** A question the ontology suggested of a database's semantic layer. */
export type CustomAnalysis = {
	id: string;
	name: string;
	description: string | null;
	state: AnalysisState;
	structured_query: StructuredQuery | null;
};

export type SuggestionDecision = {
	analysis: CustomAnalysis;
	publication: SuggestionPublication;
};

/**
 * A bulk certify or reject: the questions now in the state asked, as they
 * stand; the ids that are no suggestion, with the reason; and whether the
 * publication started, null when no question changed.
 */
export type SuggestionsBulkResult = {
	done: CustomAnalysis[];
	skipped: { id: string; reason: string }[];
	publication: SuggestionPublication | null;
};

export type SavedQueryRows = {
	semantic_project: string;
	saved_query: string;
	columns: string[];
	rows: Record<string, unknown>[];
	/** More rows came back than the response carries. */
	truncated: boolean;
	sources?: AnswerSources;
};
