// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

/** Mirrors the document models of `auto_ontology/server/models.py`. Times are ISO 8601 UTC. */

import type {
	AppClassificationState,
	DocumentState,
	Extracted,
	FileChange,
	ReviewState,
} from '@/enums/documents';

/** Where a document states something, and the link that opens the file there. */
export type DocumentCitation = {
	document_id: string;
	path: string | null;
	passage_id: string | null;
	quote: string | null;
	/** A PDF's 1-based page. */
	page?: number | null;
	heading?: string | null;
	sheet?: string | null;
	cell_range?: string | null;
	/** `text` or `scan`; null when the passages feature group could not say. */
	origin?: string | null;
	link?: string | null;
};

/** A node a statement is about or between. */
export type DocumentItemEnd = {
	kind: string | null;
	id: string | null;
	name: string | null;
};

/**
 * A statement a document made: a node (`Term`, `Acronym`, `Role`, `System`,
 * `Process`, `Step`, `BusinessRule`), a relationship (`IS_A`, `PART_OF`,
 * `RELATED_TO`, `PERFORMS`, `USES`, `ABOUT`, `SAME_AS`) from `source` to
 * `target`, or an `addition` to `target`. `text` is a definition, what an
 * addition adds, or a relationship's cardinality.
 */
export type DocumentItem = {
	kind: string;
	id: string;
	name: string | null;
	state: ReviewState;
	decided_by: string | null;
	decided_at: string | null;
	source_lost: boolean;
	source: DocumentItemEnd | null;
	target: DocumentItemEnd | null;
	text: string | null;
	synonyms: string[];
	/** The language of each synonym that is a translation. */
	languages?: Record<string, string>;
	/** The values that stand for a Term in a list of codes (`D` for Delivered). */
	codes?: string[];
	documents: string[];
	citations: DocumentCitation[];
};

/** A document of the system, as `GET api/documents` lists it. */
/** What the app made of a documents entry whose kinds say `auto`; `kinds` are what its files are read as. */
export type AppClassification = {
	state: AppClassificationState;
	kinds: string[];
	reason?: string | null;
	classified_at?: string | null;
};

export type DocumentSummary = {
	id: string;
	path: string;
	name: string | null;
	kinds: string[];
	/** Who set the kinds; null when they are the `documents` entry's. */
	kinds_set_by: string | null;
	/** Set when its entry's kinds say `auto` and no one chose its kinds. */
	app_classification?: AppClassification | null;
	status: string | null;
	error: string | null;
	format: string | null;
	/** Page counts are null when the documents feature group cannot be read. */
	pages: number | null;
	pages_with_text: number | null;
	pages_scanned: number | null;
	pages_skipped: number | null;
	pages_failed: number | null;
	passages: number | null;
	read_at: string | null;
	scan_requested: boolean;
	scan_requested_by: string | null;
	scan_requested_at: string | null;
	/** Statements by state; `rejected` only for a caller who may decide. */
	items: Partial<Record<ReviewState, number>>;
	/** Null when the documents feature group cannot be read. */
	state?: DocumentState | null;
	extracted_at?: string | null;
	extraction_version?: number | null;
	/** Opens the file in the Hopsworks file browser; null when the project is not known or the file is deleted. */
	link?: string | null;
	/** Who asked for its file to be deleted, and when; null when no one did. */
	delete_requested_by?: string | null;
	delete_requested_at?: string | null;
	/** When the documents job deleted its file. */
	file_deleted_at?: string | null;
	/** Of a `deleted` document: what was extracted from it that stays. */
	kept?: Extracted[] | null;
};

/** A file or directory of the project, as `GET api/project-files` lists it. */
export type ProjectFile = {
	path: string;
	name: string;
	dir: boolean;
	size: number;
	modified: string | null;
};

/** One page of a directory of the project, as `GET api/project-files` answers it. */
export type ProjectFileList = {
	data: ProjectFile[];
	/** How many items the directory shows; null when the app stopped reading it after the page. */
	count: number | null;
	/** Whether items follow the page. */
	has_more: boolean;
};

/**
 * A file, or a directory read with its subdirectories unless not `recursive`,
 * and the shell patterns matched against a file's path below it (`*` also
 * matches `/`).
 */
export type FileSelection = {
	path: string;
	recursive: boolean;
	include: string[];
	exclude: string[];
};

/** What a selection takes, as `POST api/documents/files/count` says. */
export type FileCount = {
	path: string;
	files: number;
	matched: number;
	readable: number;
	bytes: number;
	passages_estimate: number;
	by_extension: Record<string, number>;
	matched_sample: string[];
	left_out_sample: string[];
	/** The listing stopped at 10,000 files. */
	truncated: boolean;
};

/** What the system's fast model says a file is. */
export type FileClass = {
	path: string;
	kinds: string[];
	reason: string;
	/** Whether it was judged by the beginning of its text rather than its name alone. */
	read: boolean;
};

/** Patterns the fast model made of a description in words, with what they select. */
export type FilePatterns = {
	include: string[];
	exclude: string[];
	explanation: string;
	count: FileCount;
};

/** A `documents` entry of `ontology.yaml`. */
export type DocumentsEntry = FileSelection & {
	kinds: string[];
	scan: boolean;
	language: string | null;
	role_addresses: string[];
};

/** A file an entry selects that the documents job reads on its next run. */
export type AvailableFile = {
	path: string;
	size: number;
	modified: string | null;
	change: FileChange;
};

/** An entry, the documents it owns, and what waits to be indexed under it. */
export type DocumentsEntryView = DocumentsEntry & {
	document_ids: string[];
	available: AvailableFile[];
	/** Files listed now; null when the entry could not be listed (`error` says why). */
	files: number | null;
	truncated: boolean;
	error: string | null;
	/** Whether its path is a directory, as its listing found it, else as its name says. */
	directory: boolean;
	/** Set when its kinds say `auto`. */
	app_classification?: AppClassification | null;
};

/** The files an entry shows as its own, and those of what its directory lists that other entries show. */
export type EntryFileCounts = {
	own: number;
	elsewhere: number;
};

/** The system's documents job. */
export type DocumentsJob = {
	name: string;
	exists: boolean;
	created: boolean;
	started: boolean;
	/** Whether a run of it is queued or under way. */
	running: boolean;
	/** Quartz cron; null when it is not scheduled. */
	schedule: string | null;
	next_run: string | null;
	error: string | null;
};

/**
 * One document asked for by `POST documents/remove`, by its id or path (`asked`): whether it
 * `leaves`, no entry selecting it from then on, and why not; with a dry run, its passages.
 */
export type FileRemoval = {
	asked: string;
	id: string | null;
	path: string | null;
	leaves: boolean;
	reason: string | null;
	passages: number | null;
};

/**
 * What removing documents takes out, from a dry run: their passages, and the statements that
 * leave the graph by kind; `certified` ones stay without their only source, `shared` ones stay
 * with a source fewer, `kept` ones stay, a person having rejected or edited them.
 */
export type RemovalCounts = {
	files: number;
	passages: number;
	removed: Record<string, number>;
	statements: number;
	certified: number;
	shared: number;
	kept: number;
};

export type DocumentRemoval = {
	dry_run: boolean;
	files: FileRemoval[];
	/** With a dry run only. */
	counts: RemovalCounts | null;
};

/**
 * One document asked for by `POST documents/delete`, by its id or path (`asked`): whether its
 * file `deletes`, and why not; `kept` is what stays of it; with a dry run that takes passages,
 * how many.
 */
export type FileDeletion = {
	asked: string;
	id: string | null;
	path: string | null;
	deletes: boolean;
	reason: string | null;
	kept: Extracted[] | null;
	passages: number | null;
};

/** `counts`, with a dry run only, are of what `extracted` names; `files` in them are the files that delete. */
export type DocumentDeletion = {
	dry_run: boolean;
	extracted: Extracted[];
	files: FileDeletion[];
	counts: RemovalCounts | null;
};

export type DocumentGraphNode = {
	id: string;
	/** Its label: `Document`, `Term`, `Role`, `System`, `BusinessRule`, `Table`, `Column` or `Schema`. */
	kind: string | null;
	name: string;
	text: string | null;
	/** A Term's: `document` when a document made it, else `semantic`. */
	source: string | null;
	/** A Term's: whether it is in the organisation's glossary (see `Term.glossary`). */
	glossary?: boolean | null;
	state: ReviewState | null;
	items: DocumentItem[];
};

export type DocumentGraphLink = {
	id: string;
	/** `IS_A`, `PART_OF`, `RELATED_TO`, `ABOUT`, `SAME_AS` or `CITES`. */
	kind: string;
	source: string;
	target: string;
	name: string | null;
	cardinality: string | null;
	state: ReviewState | null;
	item: DocumentItem | null;
};

export type DocumentGraph = {
	nodes: DocumentGraphNode[];
	links: DocumentGraphLink[];
};

/** A role performing a step or a system it uses, and the statement saying so. */
export type DocumentProcessActor = {
	id: string;
	name: string | null;
	state: ReviewState;
	via: DocumentItem;
};

export type DocumentProcessStep = {
	id: string;
	position: number;
	text: string | null;
	state: ReviewState;
	item: DocumentItem;
	roles: DocumentProcessActor[];
	systems: DocumentProcessActor[];
	/** The steps a `NEXT` leads to. */
	next?: string[];
};

export type DocumentProcess = {
	id: string;
	name: string | null;
	state: ReviewState;
	documents: string[];
	item: DocumentItem;
	steps: DocumentProcessStep[];
};

/** `GET api/documents/processes`: the processes and their documents' business rules. */
export type DocumentProcesses = {
	processes: DocumentProcess[];
	/** Each rule once, whatever the number of processes; its `documents` say which state it. */
	rules: DocumentItem[];
};

/** Filters of `GET api/documents/items`. */
export type DocumentItemQuery = {
	document_id?: string;
	state?: string[];
	kind?: string[];
	node_id?: string;
};
