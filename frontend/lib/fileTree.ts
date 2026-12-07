// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import type { FileChange } from '@/enums/documents';
import type { AvailableFile, DocumentSummary } from '@/types/documents';

export type TreeFile = {
	type: 'file';
	/** Project-relative. */
	path: string;
	name: string;
	/** Null for a file only available for indexing. */
	document: DocumentSummary | null;
	/** Why Index now reads it: new, or an indexed file that changed; null when it does not. */
	change: FileChange | null;
};

export type TreeFolder = {
	type: 'folder';
	/** Project-relative; `''` for the project. */
	path: string;
	name: string;
	folders: TreeFolder[];
	files: TreeFile[];
	/** Indexed files at any depth below it. */
	indexed: number;
	/** Files only available for indexing, at any depth below it. */
	available: number;
};

export type TreeNode = TreeFolder | TreeFile;

/** A row of the tree as it is shown, with what assistive technology is told of its place. */
export type TreeRow = {
	node: TreeNode;
	key: string;
	level: number;
	/** The key of its folder's row; null at the top. */
	parent: string | null;
	position: number;
	siblings: number;
};

export const segments = (path: string): string[] => path.split('/').filter(Boolean);

/** The project-relative folder a path is in; `''` for the project. */
export const parentPath = (path: string): string => segments(path).slice(0, -1).join('/');

/** The folders a path is under, outermost first, the project left out. */
export const folderPaths = (path: string): string[] => {
	const parts = segments(path);
	return parts.slice(0, -1).map((_, index) => parts.slice(0, index + 1).join('/'));
};

export const treeKey = (node: Pick<TreeNode, 'type' | 'path'>): string =>
	`${node.type === 'folder' ? 'd' : 'f'}:${node.path}`;

const byName = (a: { name: string; path: string }, b: { name: string; path: string }) =>
	a.name.localeCompare(b.name, 'en', { numeric: true, sensitivity: 'base' }) ||
	a.path.localeCompare(b.path);

const count = (folder: TreeFolder): TreeFolder => {
	folder.folders.sort(byName).forEach(count);
	folder.files.sort(byName);
	folder.indexed =
		folder.files.filter((file) => file.document != null).length +
		folder.folders.reduce((sum, child) => sum + child.indexed, 0);
	folder.available =
		folder.files.filter((file) => file.document == null).length +
		folder.folders.reduce((sum, child) => sum + child.available, 0);
	return folder;
};

/**
 * The folders and files of the indexed documents and of the files available
 * for indexing, from their project-relative paths: a file available because
 * it changed is the indexed one, marked. `search` keeps the files whose name
 * holds it, whatever the case, and the folders they are in.
 */
export const buildFileTree = (
	documents: readonly DocumentSummary[],
	available: readonly AvailableFile[],
	search = '',
): TreeFolder => {
	const root: TreeFolder = {
		type: 'folder',
		path: '',
		name: '',
		folders: [],
		files: [],
		indexed: 0,
		available: 0,
	};
	const folders = new Map<string, TreeFolder>([['', root]]);
	const folderOf = (path: string): TreeFolder => {
		let folder = root;
		for (const name of segments(parentPath(path))) {
			const childPath = folder.path ? `${folder.path}/${name}` : name;
			let child = folders.get(childPath);
			if (child == null) {
				child = { ...root, path: childPath, name, folders: [], files: [] };
				folders.set(childPath, child);
				folder.folders.push(child);
			}
			folder = child;
		}
		return folder;
	};
	const needle = search.trim().toLowerCase();
	const files = new Map<string, TreeFile>();
	const add = (path: string, file: Omit<TreeFile, 'type' | 'path' | 'name'>) => {
		const name = segments(path).at(-1) ?? path;
		if (needle && !name.toLowerCase().includes(needle)) return;
		const made: TreeFile = { type: 'file', path, name, ...file };
		files.set(path, made);
		folderOf(path).files.push(made);
	};
	for (const document of documents) {
		if (!files.has(document.path)) add(document.path, { document, change: null });
	}
	for (const file of available) {
		const known = files.get(file.path);
		if (known != null) known.change = file.change;
		else add(file.path, { document: null, change: file.change });
	}
	return count(root);
};

/** Every folder of a tree, the project left out. */
export const allFolders = (folder: TreeFolder): string[] =>
	folder.folders.flatMap((child) => [child.path, ...allFolders(child)]);

/** The folder at `path`; null when the tree has none. */
export const findFolder = (root: TreeFolder, path: string): TreeFolder | null => {
	let folder: TreeFolder | undefined = root;
	for (const name of segments(path)) {
		folder = folder.folders.find((child) => child.name === name);
		if (folder == null) return null;
	}
	return folder;
};

/** The rows shown: the project's folders and files, and those of each `expanded` folder. */
export const visibleRows = (root: TreeFolder, expanded: ReadonlySet<string>): TreeRow[] => {
	const rows: TreeRow[] = [];
	const walk = (folder: TreeFolder, level: number, parent: string | null) => {
		const children: TreeNode[] = [...folder.folders, ...folder.files];
		children.forEach((node, index) => {
			const key = treeKey(node);
			rows.push({
				node,
				key,
				level,
				parent,
				position: index + 1,
				siblings: children.length,
			});
			if (node.type === 'folder' && expanded.has(node.path)) walk(node, level + 1, key);
		});
	};
	walk(root, 1, null);
	return rows;
};
