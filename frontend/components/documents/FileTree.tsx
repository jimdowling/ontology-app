// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useRef, useState, type KeyboardEvent } from 'react';

import { Icon, IconName } from '@/common/icons';
import { StateBadge } from '@/components/documents/DocumentRows';
import { RemovalCheckbox, type DocumentSelection } from '@/components/documents/RemoveDocuments';
import { DocumentState, FileChange } from '@/enums/documents';
import type { TreeFolder, TreeNode, TreeRow } from '@/lib/fileTree';
import { formatNumber, t } from '@/lib/i18n';

/** What a screen reader says a row is. */
export const rowLabel = (node: TreeNode): string => {
	if (node.type === 'folder')
		return node.available > 0
			? t('documents.tree.folderAvailable', {
					name: node.name,
					count: node.indexed,
					available: node.available,
				})
			: t('documents.tree.folder', { name: node.name, count: node.indexed });
	if (node.document == null) return t('documents.tree.fileAvailable', { name: node.name });
	return node.change === FileChange.Changed
		? t('documents.tree.fileChanged', { name: node.name })
		: node.name;
};

type FileTreeProps = {
	rows: TreeRow[];
	expanded: ReadonlySet<string>;
	selectedKey: string | null;
	/** The row to move the focus to, once it is shown; bumped with `focusRequest`. */
	focusKey: string | null;
	focusRequest: number;
	onToggle: (folder: TreeFolder, open: boolean) => void;
	onOpen: (node: TreeNode) => void;
	/** The files chosen for removal: a checkbox per indexed file, for a member who may remove them. */
	selection?: DocumentSelection;
};

/**
 * The folders and files as an ARIA tree: one row in the tab order, the
 * arrow keys moving between the rows shown, Right and Left opening and
 * closing a folder, Home and End, and Enter opening a file's details or a
 * folder.
 */
export const FileTree = ({
	rows,
	expanded,
	selectedKey,
	focusKey,
	focusRequest,
	onToggle,
	onOpen,
	selection,
}: FileTreeProps) => {
	const elements = useRef(new Map<string, HTMLDivElement>());
	const [focused, setFocused] = useState<string | null>(null);
	// A new object each time, so that moving to the row already focused focuses it again.
	const [moveTo, setMoveTo] = useState<{ key: string } | null>(null);
	const [prevRequest, setPrevRequest] = useState(focusRequest);
	if (focusRequest !== prevRequest) {
		setPrevRequest(focusRequest);
		if (focusKey != null) setMoveTo({ key: focusKey });
	}

	useEffect(() => {
		if (moveTo == null) return;
		elements.current.get(moveTo.key)?.focus();
	}, [moveTo]);

	const keys = rows.map((row) => row.key);
	const tabStop =
		[focused, selectedKey].find((key) => key != null && keys.includes(key)) ?? keys[0];

	const move = (key: string | undefined) => {
		if (key == null) return;
		setMoveTo({ key });
	};

	const onKeyDown = (event: KeyboardEvent<HTMLDivElement>, index: number) => {
		const row = rows[index];
		const node = row.node;
		const open = node.type === 'folder' && expanded.has(node.path);
		switch (event.key) {
			case 'ArrowDown':
				move(keys[index + 1]);
				break;
			case 'ArrowUp':
				move(keys[index - 1]);
				break;
			case 'Home':
				move(keys[0]);
				break;
			case 'End':
				move(keys.at(-1));
				break;
			case 'ArrowRight':
				if (node.type !== 'folder') return;
				if (!open) onToggle(node, true);
				else if (rows[index + 1]?.parent === row.key) move(keys[index + 1]);
				break;
			case 'ArrowLeft':
				if (open && node.type === 'folder') onToggle(node, false);
				else move(row.parent ?? undefined);
				break;
			case 'Enter':
				onOpen(node);
				break;
			default:
				return;
		}
		event.preventDefault();
	};

	return (
		<div role="tree" aria-label={t('documents.tree.label')} className="space-y-px">
			{rows.map((row, index) => {
				const { node } = row;
				const folder = node.type === 'folder';
				const open = folder && expanded.has(node.path);
				const waiting = !folder && node.document == null;
				const state = !folder ? node.document?.state : null;
				return (
					<div
						key={row.key}
						ref={(element) => {
							if (element) elements.current.set(row.key, element);
							else elements.current.delete(row.key);
						}}
						role="treeitem"
						aria-level={row.level}
						aria-setsize={row.siblings}
						aria-posinset={row.position}
						aria-expanded={folder ? open : undefined}
						aria-selected={row.key === selectedKey}
						aria-label={rowLabel(node)}
						tabIndex={row.key === tabStop ? 0 : -1}
						onFocus={() => setFocused(row.key)}
						onKeyDown={(event) => onKeyDown(event, index)}
						onClick={() => {
							setFocused(row.key);
							onOpen(node);
						}}
						className={`flex min-h-7 cursor-pointer items-center gap-1.5 rounded-md px-1.5 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring/50 ${
							row.key === selectedKey
								? 'bg-muted font-medium text-foreground'
								: 'text-foreground hover:bg-muted/70'
						} ${waiting ? 'text-muted-foreground' : ''}`}
					>
						{Array.from({ length: row.level - 1 }, (_, depth) => (
							<span key={depth} className="w-4 shrink-0" aria-hidden />
						))}
						{folder ? (
							<Icon
								name={open ? IconName.ChevronDown : IconName.ChevronRight}
								className="size-3.5 shrink-0 text-muted-foreground"
								aria-hidden
							/>
						) : selection != null && node.document != null ? (
							<RemovalCheckbox document={node.document} selection={selection} />
						) : (
							<span className="w-3.5 shrink-0" aria-hidden />
						)}
						<Icon
							name={folder ? IconName.Folder : IconName.Document}
							className={`size-3.5 shrink-0 ${waiting ? 'opacity-60' : 'text-muted-foreground'}`}
							aria-hidden
						/>
						<span className={`min-w-0 flex-1 truncate ${waiting ? 'opacity-70' : ''}`}>
							{node.name}
						</span>
						{folder ? (
							<span
								aria-hidden
								className="shrink-0 text-muted-foreground tabular-nums"
							>
								{formatNumber(node.indexed)}
								{node.available > 0 && (
									<span className="opacity-70">
										{' '}
										+{formatNumber(node.available)}
									</span>
								)}
							</span>
						) : waiting ? (
							<span
								aria-hidden
								className="shrink-0 rounded-full border border-border px-1.5 text-[10px]"
							>
								{t('documents.available.badge')}
							</span>
						) : (
							<>
								{node.change === FileChange.Changed && (
									<span
										aria-hidden
										className="shrink-0 rounded-full border border-border px-1.5 text-[10px] text-muted-foreground"
									>
										{t('documents.available.changed')}
									</span>
								)}
								{state != null && state !== DocumentState.Indexed && (
									<span aria-hidden className="shrink-0">
										<StateBadge state={state} />
									</span>
								)}
							</>
						)}
					</div>
				);
			})}
		</div>
	);
};
