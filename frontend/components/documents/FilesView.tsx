// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { Fragment, useMemo, useState } from 'react';

import { Icon, IconName } from '@/common/icons';
import { SearchInput } from '@/common/SearchInput';
import { DocumentDetails } from '@/components/documents/DocumentDetails';
import { FileTree } from '@/components/documents/FileTree';
import type { DocumentSelection } from '@/components/documents/RemoveDocuments';
import { FileChange, type KindFilter } from '@/enums/documents';
import { fileName } from '@/lib/documents';
import {
	allFolders,
	buildFileTree,
	findFolder,
	folderPaths,
	parentPath,
	segments,
	treeKey,
	visibleRows,
	type TreeFolder,
	type TreeNode,
} from '@/lib/fileTree';
import { t, tx } from '@/lib/i18n';
import type { AvailableFile, DocumentSummary, DocumentsEntryView } from '@/types/documents';

const FOLDER_KEY = 'd:';
const FILE_KEY = 'f:';

type FilesViewProps = {
	/** The documents and entries the kind filter shows. */
	documents: DocumentSummary[];
	entries: DocumentsEntryView[];
	/** Every document and entry, for the file opened by a link whatever the filter. */
	allDocuments: DocumentSummary[];
	allEntries: DocumentsEntryView[];
	/** The document whose details are open. */
	fileId: string | null;
	onOpenFile: (documentId: string | null) => void;
	/** The kind filter, which the details' links keep. */
	kind: KindFilter;
	/** The files chosen for removal, for a member who may remove them. */
	selection?: DocumentSelection;
};

/**
 * The indexed files as the folders of the project hold them, with the files
 * Index now would add greyed, a breadcrumb of the folder in view, a search
 * by name, and the details of the file selected beside them.
 */
export const FilesView = ({
	documents,
	entries,
	allDocuments,
	allEntries,
	fileId,
	onOpenFile,
	kind,
	selection,
}: FilesViewProps) => {
	const [search, setSearch] = useState('');
	const [localKey, setLocalKey] = useState<string | null>(null);
	const [focus, setFocus] = useState<{ key: string | null; request: number }>({
		key: null,
		request: 0,
	});

	const available = useMemo(() => {
		const byPath = new Map<string, AvailableFile>();
		entries.forEach((entry) => entry.available.forEach((file) => byPath.set(file.path, file)));
		return [...byPath.values()];
	}, [entries]);
	const tree = useMemo(
		() => buildFileTree(documents, available, search),
		[documents, available, search],
	);
	const opened = fileId == null ? null : (allDocuments.find((d) => d.id === fileId) ?? null);
	// A file available for indexing that the kind filter now hides is no longer selected.
	if (
		localKey?.startsWith(FILE_KEY) &&
		!available.some((file) => file.path === localKey.slice(FILE_KEY.length))
	)
		setLocalKey(null);

	const [expanded, setExpanded] = useState<ReadonlySet<string>>(
		() =>
			new Set([
				...tree.folders.map((folder) => folder.path),
				...(opened ? folderPaths(opened.path) : []),
			]),
	);
	/** The folder in view while nothing is selected: the folder of the file whose details closed. */
	const [kept, setKept] = useState('');
	// A file opened by a link or from another tab shows in its folder.
	const [prevOpened, setPrevOpened] = useState(opened?.path ?? null);
	if ((opened?.path ?? null) !== prevOpened) {
		setPrevOpened(opened?.path ?? null);
		if (opened != null) {
			setLocalKey(null);
			setExpanded((current) => new Set([...current, ...folderPaths(opened.path)]));
		} else if (prevOpened != null && !documents.some((d) => d.path === prevOpened))
			// The kind filter hid the file and closed its details.
			setKept(parentPath(prevOpened));
	}
	// A search opens every folder holding a match.
	const [prevSearch, setPrevSearch] = useState(search);
	if (search !== prevSearch) {
		setPrevSearch(search);
		if (search.trim() !== '')
			setExpanded((current) => new Set([...current, ...allFolders(tree)]));
	}

	const rows = useMemo(() => visibleRows(tree, expanded), [tree, expanded]);
	const selectedKey = opened != null ? treeKey({ type: 'file', path: opened.path }) : localKey;
	const selectedPath = selectedKey?.slice(2) ?? '';
	const inView =
		selectedKey == null
			? kept
			: selectedKey.startsWith(FOLDER_KEY)
				? selectedPath
				: parentPath(selectedPath);

	const toggle = (folder: TreeFolder, open: boolean) =>
		setExpanded((current) => {
			const next = new Set(current);
			if (open) next.add(folder.path);
			else next.delete(folder.path);
			return next;
		});

	const openNode = (node: TreeNode) => {
		if (node.type === 'folder') {
			toggle(node, !expanded.has(node.path));
			setLocalKey(treeKey(node));
			onOpenFile(null);
		} else if (node.document != null) {
			setLocalKey(null);
			onOpenFile(node.document.id);
		} else {
			setLocalKey(treeKey(node));
			onOpenFile(null);
		}
	};

	const goTo = (path: string) => {
		onOpenFile(null);
		if (path === '') {
			setLocalKey(null);
			setKept('');
			setFocus((current) => ({ key: rows[0]?.key ?? null, request: current.request + 1 }));
			return;
		}
		const key = treeKey({ type: 'folder', path });
		setExpanded((current) => new Set([...current, ...folderPaths(path), path]));
		setLocalKey(key);
		setFocus((current) => ({ key, request: current.request + 1 }));
	};

	const crumbs = segments(inView).map((name, index, all) => ({
		name,
		path: all.slice(0, index + 1).join('/'),
	}));

	return (
		<div className="grid gap-4 lg:grid-cols-[minmax(16rem,24rem)_minmax(0,1fr)]">
			<div className="min-w-0 space-y-2 rounded-lg border border-border bg-card p-3">
				<nav
					aria-label={t('documents.files.folderInView')}
					className="flex flex-wrap items-center gap-1 text-xs"
				>
					{[{ name: t('documents.files.project'), path: '' }, ...crumbs].map(
						(crumb, index, all) => (
							<Fragment key={crumb.path}>
								{index > 0 && (
									<Icon
										name={IconName.ChevronRight}
										className="size-3 shrink-0 text-muted-foreground"
										aria-hidden
									/>
								)}
								{index === all.length - 1 ? (
									<span
										aria-current="location"
										className="font-medium text-foreground"
									>
										{crumb.name}
									</span>
								) : (
									<button
										type="button"
										onClick={() => goTo(crumb.path)}
										className="rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
									>
										{crumb.name}
									</button>
								)}
							</Fragment>
						),
					)}
				</nav>
				<SearchInput
					value={search}
					onChange={setSearch}
					placeholder={t('documents.files.searchPlaceholder')}
					aria-label={t('documents.files.searchLabel')}
				/>
				<div className="max-h-[65vh] overflow-y-auto">
					{rows.length === 0 ? (
						<p className="px-1 py-2 text-xs text-muted-foreground">
							{search.trim() !== ''
								? t('documents.files.noMatch', { search: search.trim() })
								: t('documents.files.noneOfKind')}
						</p>
					) : (
						<FileTree
							rows={rows}
							expanded={expanded}
							selectedKey={selectedKey}
							focusKey={focus.key}
							focusRequest={focus.request}
							onToggle={toggle}
							onOpen={openNode}
							selection={selection}
						/>
					)}
				</div>
			</div>
			<div className="min-w-0 rounded-lg border border-border bg-card p-4">
				{opened != null ? (
					<DocumentDetails
						key={opened.id}
						document={opened}
						entry={
							allEntries.find((entry) => entry.document_ids.includes(opened.id)) ??
							null
						}
						kind={kind}
						onClose={() => {
							setKept(parentPath(opened.path));
							onOpenFile(null);
						}}
					/>
				) : selectedKey?.startsWith(FOLDER_KEY) ? (
					<FolderSummary folder={findFolder(tree, selectedPath)} path={selectedPath} />
				) : selectedKey?.startsWith(FILE_KEY) ? (
					<AvailableSummary
						path={selectedPath}
						file={available.find((file) => file.path === selectedPath) ?? null}
						entry={
							entries.find((entry) =>
								entry.available.some((file) => file.path === selectedPath),
							) ?? null
						}
					/>
				) : (
					<p className="text-xs text-muted-foreground">
						{t('documents.files.selectFile')}
					</p>
				)}
			</div>
		</div>
	);
};

const FolderSummary = ({ folder, path }: { folder: TreeFolder | null; path: string }) => (
	<section
		aria-label={t('documents.details.label', { name: path })}
		className="space-y-1 text-xs"
	>
		<h3 className="font-mono text-sm font-semibold wrap-anywhere text-foreground">{path}</h3>
		{folder != null && (
			<p className="text-foreground">
				{folder.available > 0
					? t('documents.files.folderIndexedAvailable', {
							count: folder.indexed,
							available: t('documents.count.files', { count: folder.available }),
						})
					: t('documents.files.folderIndexed', { count: folder.indexed })}
			</p>
		)}
		<p className="text-muted-foreground">{t('documents.files.selectFile')}</p>
	</section>
);

type AvailableSummaryProps = {
	path: string;
	file: AvailableFile | null;
	entry: DocumentsEntryView | null;
};

const AvailableSummary = ({ path, file, entry }: AvailableSummaryProps) => (
	<section
		aria-label={t('documents.details.label', { name: fileName(path) })}
		className="space-y-2 text-xs"
	>
		<div className="space-y-1">
			<h3 className="text-sm font-semibold wrap-anywhere text-foreground">
				{fileName(path)}
			</h3>
			<p className="font-mono text-[11px] wrap-anywhere text-muted-foreground">{path}</p>
		</div>
		<p className="text-foreground">
			{file?.change === FileChange.Changed
				? t('documents.files.changedSummary')
				: t('documents.files.availableSummary')}
		</p>
		{entry != null && (
			<p className="text-muted-foreground">
				{file != null
					? tx('documents.files.inEntrySize', {
							path: <span className="font-mono">{entry.path}</span>,
							size: t('documents.count.bytes', { count: file.size }),
						})
					: tx('documents.files.inEntry', {
							path: <span className="font-mono">{entry.path}</span>,
						})}
			</p>
		)}
	</section>
);
