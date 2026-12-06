// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import type { ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router';

import { Badge } from '@/common/Badge';
import { Icon, IconName } from '@/common/icons';
import { BadgeVariant } from '@/enums/badge';
import { PassageOrigin } from '@/enums/documents';
import { documentHref, kindFilterOf, passagePlace } from '@/lib/documents';
import { t } from '@/lib/i18n';

type PassageCitationProps = {
	/** The document's file name. */
	name: string;
	/** Makes the name open the document's details in Data > Documents, under the URL's kind filter. */
	documentId?: string | null;
	page?: number | null;
	heading?: string | null;
	sheet?: string | null;
	cell_range?: string | null;
	origin?: string | null;
	quote?: string | null;
	/** Opens the file in the Hopsworks file browser, at its page. */
	link?: string | null;
	/** Shown before the name, such as the citation's number. */
	marker?: ReactNode;
	children?: ReactNode;
};

/** A passage a statement or an answer cites: its document, where in it, the quote, and the link to the file. */
export const PassageCitation = ({
	name,
	documentId,
	page,
	heading,
	sheet,
	cell_range,
	origin,
	quote,
	link,
	marker,
	children,
}: PassageCitationProps) => {
	const [searchParams] = useSearchParams();
	const place = passagePlace({ page, heading, sheet, cell_range });
	return (
		<div className="min-w-0 space-y-1.5 text-xs leading-relaxed">
			<div className="flex flex-wrap items-center gap-x-2 gap-y-1">
				{marker}
				{documentId ? (
					<Link
						to={documentHref(documentId, kindFilterOf(searchParams.get('kind')))}
						className="font-medium text-foreground underline-offset-2 hover:text-primary-strong hover:underline"
					>
						{name}
					</Link>
				) : (
					<span className="font-medium text-foreground">{name}</span>
				)}
				{place && <span className="text-muted-foreground">{place}</span>}
				{origin === PassageOrigin.Scan && (
					<Badge variant={BadgeVariant.Notice}>{t('documents.citation.fromScan')}</Badge>
				)}
				{link && (
					<a
						href={link}
						target="_blank"
						rel="noopener noreferrer"
						className="inline-flex h-6 items-center gap-1 rounded-md border border-border bg-background px-2 font-medium text-foreground transition-colors outline-none hover:bg-muted focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:border-input dark:bg-input/30 dark:hover:bg-input/50"
					>
						{t('documents.citation.openFile')}
						<Icon name={IconName.ExternalLink} className="size-3" />
					</a>
				)}
			</div>
			{quote && (
				<blockquote className="wrap-anywhere border-l-2 border-primary/50 pl-2.5 text-foreground">
					{quote}
				</blockquote>
			)}
			{children}
		</div>
	);
};
