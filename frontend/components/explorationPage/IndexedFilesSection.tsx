// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useId } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';

import { Icon, IconName } from '@/common/icons';
import { SkeletonRows } from '@/common/Skeleton';
import { DocumentRows } from '@/components/documents/DocumentRows';
import { Permission } from '@/enums/auth';
import { useMe } from '@/hooks/useMe';
import { useRememberedFlag } from '@/hooks/useRememberedFlag';
import { DOCUMENTS_VIEW, documentsByEntry, kindsLabel } from '@/lib/documents';
import { documentQueries } from '@/lib/queries/documents';

export const FILES_OPEN_KEY = 'ontology.exploration.files.open';

const LINK_CLASS =
	'font-medium text-primary-strong underline underline-offset-2 hover:text-foreground';

const GROUP_HEADING_CLASS = 'flex flex-wrap items-center gap-2';

/**
 * The files the system's documents entries have indexed, under the Data
 * view's graph: grouped by entry, from the reads Data > Documents makes, to
 * which it links for adding and indexing files. Collapsible; open or closed
 * is remembered by the browser.
 */
export const IndexedFilesSection = () => {
	const bodyId = useId();
	const { can } = useMe();
	const [open, toggle] = useRememberedFlag(FILES_OPEN_KEY, () => true);
	const entries = useQuery(documentQueries.entries());
	const documents = useQuery(documentQueries.list());

	const loaded = entries.data != null && documents.data != null;
	const failed = entries.error ?? documents.error;
	const { groups, orphans } = documentsByEntry(entries.data?.entries ?? [], documents.data ?? []);
	const count = groups.reduce((sum, group) => sum + group.documents.length, 0) + orphans.length;
	const nothing = loaded && groups.length === 0 && orphans.length === 0;

	return (
		<section
			aria-label="Indexed files"
			className={`flex shrink-0 flex-col border-t border-border bg-card ${
				open && !nothing && failed == null ? 'h-[35%]' : ''
			}`}
		>
			<header className="flex h-10 shrink-0 items-center gap-3 px-4">
				<h2 className="min-w-0">
					<button
						type="button"
						aria-expanded={open}
						aria-controls={bodyId}
						onClick={toggle}
						className="inline-flex items-center gap-1.5 rounded-md text-sm font-semibold text-foreground outline-none hover:text-primary-strong focus-visible:ring-3 focus-visible:ring-ring/50"
					>
						<Icon
							name={open ? IconName.ChevronDown : IconName.ChevronRight}
							className="size-4 shrink-0 text-muted-foreground"
						/>
						{loaded ? `Indexed files (${count})` : 'Indexed files'}
					</button>
				</h2>
				<Link to={DOCUMENTS_VIEW} className={`ml-auto text-xs ${LINK_CLASS}`}>
					Manage documents
				</Link>
			</header>
			{open && (
				<div id={bodyId} className="min-h-0 flex-1 overflow-y-auto px-4 pb-3">
					{failed != null ? (
						<p role="alert" className="text-xs text-destructive-foreground">
							Could not load the indexed files: {failed.message}
						</p>
					) : !loaded ? (
						<SkeletonRows rows={2} />
					) : (
						<>
							{groups.length === 0 && (
								<p className="text-xs text-muted-foreground">
									No documents are configured yet;{' '}
									{can(Permission.DocumentManage)
										? 'add files for indexing in '
										: 'a Data owner adds files for indexing in '}
									<Link to={DOCUMENTS_VIEW} className={LINK_CLASS}>
										Data &gt; Documents
									</Link>
									.
								</p>
							)}
							{!nothing && (
								<ul
									aria-label="Indexed files by entry"
									className="divide-y divide-border"
								>
									{groups.map(({ entry, documents: owned }) => (
										<li key={entry.path} className="space-y-1.5 py-2">
											<div className={GROUP_HEADING_CLASS}>
												<h3 className="min-w-0 font-mono text-xs font-semibold wrap-anywhere text-foreground">
													{entry.path}
												</h3>
												<span className="rounded-full border border-border bg-muted px-2 py-0.5 text-[11px] font-medium">
													{kindsLabel(entry.kinds)}
												</span>
											</div>
											{entry.error && (
												<p className="text-xs text-destructive-foreground">
													{entry.error}
												</p>
											)}
											{owned.length > 0 ? (
												<DocumentRows documents={owned} />
											) : (
												<p className="text-xs text-muted-foreground">
													No file of it is indexed yet.
												</p>
											)}
										</li>
									))}
									{orphans.length > 0 && (
										<li className="space-y-1.5 py-2">
											<div className={GROUP_HEADING_CLASS}>
												<h3 className="text-xs font-semibold text-foreground">
													In no entry
												</h3>
												<span className="text-xs text-muted-foreground">
													The next documents run takes these out.
												</span>
											</div>
											<DocumentRows documents={orphans} />
										</li>
									)}
								</ul>
							)}
						</>
					)}
				</div>
			)}
		</section>
	);
};
