// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { requests } from './requests';
import type { ResponseWithCount } from './types';
import type { Extracted } from '@/enums/documents';
import type {
	DocumentDeletion,
	DocumentGraph,
	DocumentItem,
	DocumentItemQuery,
	DocumentProcess,
	DocumentRemoval,
	DocumentSummary,
	DocumentsEntry,
	DocumentsEntryView,
	DocumentsJob,
	FileClass,
	FileCount,
	FilePatterns,
	FileSelection,
	ProjectFileList,
} from '@/types/documents';

/** Documents one removal names at most. */
export const DOCUMENT_REMOVE_LIMIT = 200;

/** The system's documents, what they state, and an owner's review and requests (HWORKS-3942). */
export const documentsApi = {
	list: () => requests.get<ResponseWithCount<DocumentSummary[]>>('documents'),

	/** How many documents the list shows in state `indexed`; null when the app cannot read them. */
	indexedCount: () => requests.get<{ data: { indexed: number | null } }>('documents/count'),

	/** 409 with the reason when no page can be scanned. */
	scan: (documentId: string) =>
		requests.post<{ data: DocumentSummary }>(
			`documents/${encodeURIComponent(documentId)}/scan`,
		),

	/** `null` gives the document back the kinds of its `documents` entry. */
	setKinds: (documentId: string, kinds: string[] | null) =>
		requests.put<{ data: DocumentSummary }>(
			`documents/${encodeURIComponent(documentId)}/kinds`,
			{ kinds },
		),

	items: ({ document_id, state, kind, node_id }: DocumentItemQuery = {}) =>
		requests.get<ResponseWithCount<DocumentItem[]>>('documents/items', {
			document_id,
			state,
			kind,
			node_id,
		}),

	certify: (item: Pick<DocumentItem, 'kind' | 'id'>) =>
		requests.post<{ data: DocumentItem }>(
			`documents/items/${encodeURIComponent(item.kind)}/${encodeURIComponent(item.id)}/certify`,
		),

	reject: (item: Pick<DocumentItem, 'kind' | 'id'>) =>
		requests.post<{ data: DocumentItem }>(
			`documents/items/${encodeURIComponent(item.kind)}/${encodeURIComponent(item.id)}/reject`,
		),

	graph: () => requests.get<{ data: DocumentGraph }>('documents/graph'),

	/** The processes, and `rules`: the business rules their documents state, each once. */
	processes: () =>
		requests.get<ResponseWithCount<DocumentProcess[]> & { rules: DocumentItem[] }>(
			'documents/processes',
		),

	/** One page of a directory of the project, `''` for its root; 403 for a guarded path. */
	projectFiles: (path: string, offset = 0, limit = 200) =>
		requests.get<ProjectFileList>('project-files', { path, offset, limit }),

	countFiles: (selection: FileSelection) =>
		requests.post<{ data: FileCount }>('documents/files/count', selection),

	/** `readText: false` sends the model the files' names only. 409 when it does not answer. */
	classify: (paths: string[], readText: boolean) =>
		requests.post<{ data: FileClass[] }>('documents/classify', {
			paths,
			read_text: readText,
		}),

	patterns: (path: string, recursive: boolean, request: string) =>
		requests.post<{ data: FilePatterns }>('documents/patterns', { path, recursive, request }),

	entries: () =>
		requests.get<{ data: DocumentsEntryView[]; job: DocumentsJob }>('documents/entries'),

	/** Adds the entries, each in place of one of its path; `run` starts the documents job. */
	addEntries: (entries: Partial<DocumentsEntry>[], run: boolean) =>
		requests.post<{ data: DocumentsEntry[]; job: DocumentsJob | null }>('documents/entries', {
			entries,
			run,
		}),

	removeEntry: (path: string) =>
		requests.delete<{ data: DocumentsEntry[] }>(
			`documents/entries?path=${encodeURIComponent(path)}`,
		),

	/** Starts the documents job, made first from the ingest job when the system has none. */
	run: () => requests.post<{ job: DocumentsJob }>('documents/run'),

	/**
	 * Takes up to `DOCUMENT_REMOVE_LIMIT` documents out of every entry, which the documents job's
	 * next run, started now, takes out of the index and the graph; `dryRun` only counts what leaves.
	 */
	remove: (ids: string[], dryRun: boolean) =>
		requests.post<{ data: DocumentRemoval; job: DocumentsJob | null }>('documents/remove', {
			ids,
			dry_run: dryRun,
		}),

	/**
	 * Asks for the files of up to `DOCUMENT_REMOVE_LIMIT` documents to be deleted from the project,
	 * which the documents job's next run, started now, does, with what `extracted` names of them;
	 * the rest stays in the system. `dryRun` only counts what goes. The system's owner only.
	 */
	deleteFiles: (ids: string[], extracted: Extracted[], dryRun: boolean) =>
		requests.post<{ data: DocumentDeletion; job: DocumentsJob | null }>('documents/delete', {
			ids,
			extracted,
			dry_run: dryRun,
		}),
};
