// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';

import { FileChange } from '@/enums/documents';
import { summary } from '@/test/documents';
import { buildFileTree, folderPaths, parentPath, visibleRows } from './fileTree';

const doc = (path: string) => summary({ id: path, path, name: path.split('/').pop() });
const waiting = (path: string, change = FileChange.New) => ({
	path,
	size: 1,
	modified: null,
	change,
});

describe('the folders and files of the indexed documents', () => {
	it('nests each file in its folders and counts what is under each', () => {
		const tree = buildFileTree(
			[doc('Resources/wwi/a.pdf'), doc('Resources/wwi/sub/b.pdf'), doc('Users/owner/c.md')],
			[waiting('Resources/wwi/new.docx')],
		);
		expect(
			tree.folders.map((folder) => [folder.name, folder.indexed, folder.available]),
		).toEqual([
			['Resources', 2, 1],
			['Users', 1, 0],
		]);
		const [wwi] = tree.folders[0].folders;
		expect(wwi.path).toBe('Resources/wwi');
		expect(wwi.folders.map((folder) => folder.path)).toEqual(['Resources/wwi/sub']);
		expect(wwi.files.map((file) => [file.name, file.document?.id ?? null])).toEqual([
			['a.pdf', 'Resources/wwi/a.pdf'],
			['new.docx', null],
		]);
	});

	it('marks an indexed file that changed instead of listing it twice', () => {
		const tree = buildFileTree(
			[doc('Resources/a.pdf')],
			[waiting('Resources/a.pdf', FileChange.Changed)],
		);
		const [file] = tree.folders[0].files;
		expect(tree.folders[0].files).toHaveLength(1);
		expect(file.change).toBe(FileChange.Changed);
		expect(tree.folders[0].available).toBe(0);
	});

	it('sorts by name, numbers by value and whatever the case', () => {
		const tree = buildFileTree(
			[
				'Resources/b.pdf',
				'Resources/A.pdf',
				'Resources/file10.pdf',
				'Resources/file9.pdf',
			].map(doc),
			[],
		);
		expect(tree.folders[0].files.map((file) => file.name)).toEqual([
			'A.pdf',
			'b.pdf',
			'file9.pdf',
			'file10.pdf',
		]);
	});

	it('keeps the files whose name holds the search, and their folders', () => {
		const tree = buildFileTree(
			[doc('Resources/wwi/Order_guide.docx'), doc('Resources/other/glossary.pdf')],
			[waiting('Resources/wwi/order_codes.xlsx')],
			' ORDER ',
		);
		expect(tree.folders[0].folders.map((folder) => folder.name)).toEqual(['wwi']);
		expect(tree.folders[0].indexed).toBe(1);
		expect(tree.folders[0].available).toBe(1);
	});

	it('lists the rows shown, with their level and place among their siblings', () => {
		const tree = buildFileTree([doc('Resources/wwi/a.pdf'), doc('Resources/b.pdf')], []);
		const rows = (open: string[]) =>
			visibleRows(tree, new Set(open)).map((row) => [
				row.key,
				row.level,
				row.position,
				row.siblings,
				row.parent,
			]);
		expect(rows([])).toEqual([['d:Resources', 1, 1, 1, null]]);
		expect(rows(['Resources', 'Resources/wwi'])).toEqual([
			['d:Resources', 1, 1, 1, null],
			['d:Resources/wwi', 2, 1, 2, 'd:Resources'],
			['f:Resources/wwi/a.pdf', 3, 1, 1, 'd:Resources/wwi'],
			['f:Resources/b.pdf', 2, 2, 2, 'd:Resources'],
		]);
	});

	it('names the folders a path is under', () => {
		expect(folderPaths('Resources/wwi/a.pdf')).toEqual(['Resources', 'Resources/wwi']);
		expect(parentPath('Resources/wwi/a.pdf')).toBe('Resources/wwi');
		expect(parentPath('a.pdf')).toBe('');
	});
});
