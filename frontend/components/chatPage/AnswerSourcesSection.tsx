// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type { ReactNode } from 'react';
import { formatDate } from '@/common/date';
import { IconName } from '@/common/icons';
import { formatNumber, t, tx, type TextKey } from '@/lib/i18n';
import { AnswerCard } from './AnswerCard';
import type {
	AnswerSources,
	SourceEntityResolution,
	SourceEntitySpelling,
	SourceModels,
} from '@/types/answerSources';

const seconds = (from: string, to: string): string =>
	t('chat.sources.seconds', {
		seconds: formatNumber((new Date(to).getTime() - new Date(from).getTime()) / 1000, {
			minimumFractionDigits: 1,
			maximumFractionDigits: 1,
		}),
	});

const modelsText = (models: SourceModels): string => {
	const named = [
		models.reasoning_llm
			? t('chat.sources.model.reasoning', { model: models.reasoning_llm })
			: null,
		models.non_reasoning_llm
			? t('chat.sources.model.nonReasoning', { model: models.non_reasoning_llm })
			: null,
		models.embedding ? t('chat.sources.model.embedding', { model: models.embedding }) : null,
	].filter(Boolean);
	return named.length > 0 ? named.join(', ') : t('chat.sources.none');
};

const methodText = (resolution: SourceEntityResolution): string => {
	if (resolution.method === 'embedding') {
		return t('chat.sources.method.embedding', {
			score: formatNumber(resolution.score, { maximumFractionDigits: 20 }),
		});
	}
	const known: Record<string, TextKey> = { normalised: 'chat.sources.method.normalised' };
	return resolution.method in known ? t(known[resolution.method]) : resolution.method;
};

const spellingText = (spelling: SourceEntitySpelling): string => {
	const where = [spelling.database, spelling.schema_name, spelling.table, spelling.column]
		.filter(Boolean)
		.join('.');
	return `${where}: ${spelling.values.map((value) => `'${value}'`).join(', ')}`;
};

const resolutionText = (resolution: SourceEntityResolution): string =>
	resolution.canonical_name
		? t('chat.sources.resolution.named', {
				mention: resolution.mention,
				term: resolution.term,
				name: resolution.canonical_name,
				method: methodText(resolution),
			})
		: t('chat.sources.resolution.unnamed', {
				mention: resolution.mention,
				term: resolution.term,
				method: methodText(resolution),
			});

const Resolution = ({ resolution }: { resolution: SourceEntityResolution }) => (
	<li>
		{resolutionText(resolution)}
		{(resolution.spellings.length > 0 || resolution.omitted > 0) && (
			<ul className="list-disc pl-5">
				{resolution.spellings.map((spelling) => (
					<li key={`${spelling.database}.${spelling.table}.${spelling.column}`}>
						<span className="font-mono">{spellingText(spelling)}</span>
					</li>
				))}
				{resolution.omitted > 0 && (
					<li>{t('chat.sources.moreSpellings', { count: resolution.omitted })}</li>
				)}
			</ul>
		)}
	</li>
);

const resolutionsText = (count: number): string =>
	count === 0 ? t('chat.sources.none') : t('chat.sources.resolutionsApplied', { count });

const Row = ({ label, children }: { label: string; children: ReactNode }) => (
	<div>
		<dt className="inline text-muted-foreground">{label}: </dt>
		<dd className="inline">{children}</dd>
	</div>
);

type AnswerSourcesSectionProps = {
	sources: AnswerSources;
	className?: string;
};

/** The collapsed "Sources" card under an answer. */
export const AnswerSourcesSection = ({ sources, className }: AnswerSourcesSectionProps) => {
	const semantic = sources.semantic_query;
	const passages = sources.passages ?? [];
	const cited = passages.filter((passage) => passage.number != null).length;

	return (
		<AnswerCard
			label={t('chat.sources.label')}
			icon={IconName.Database}
			collapsible
			className={className}
		>
			<dl className="space-y-1 leading-relaxed text-foreground">
				<Row label={t('chat.sources.question')}>{sources.question}</Row>
				<Row label={t('chat.sources.asked')}>
					{t('chat.sources.askedAt', {
						date: formatDate(sources.started_at, 'dateTimeSeconds'),
						duration: seconds(sources.started_at, sources.finished_at),
					})}
				</Row>
				<Row label={t('chat.sources.generation')}>
					{sources.ontology_generation ?? t('chat.sources.nonePublished')}
				</Row>
				<Row label={t('chat.sources.semanticLayer')}>
					{semantic
						? tx('chat.sources.semanticQuery', {
								query: <span className="font-mono">{semantic.saved_query}</span>,
								project: <span className="font-mono">{semantic.project}</span>,
								build:
									semantic.build == null
										? t('chat.sources.buildUnknown')
										: t('chat.sources.build', {
												build: String(semantic.build),
											}),
							})
						: t('chat.sources.noQuery')}
				</Row>
				<Row label={t('chat.sources.models')}>{modelsText(sources.models)}</Row>
				{passages.length > 0 && (
					<Row label={t('chat.sources.documents')}>
						{passages.length > cited
							? t('chat.sources.passagesCitedAndPlanned', {
									count: cited,
									planned: passages.length - cited,
								})
							: t('chat.sources.passagesCited', { count: cited })}
					</Row>
				)}
				<Row label={t('chat.sources.resolutions')}>
					{sources.entity_resolution_skipped
						? t('chat.sources.resolutionsSkipped', {
								resolutions: resolutionsText(sources.entity_resolutions.length),
								reason: sources.entity_resolution_skipped,
							})
						: resolutionsText(sources.entity_resolutions.length)}
				</Row>
			</dl>
			{sources.entity_resolutions.length > 0 && (
				<ul
					aria-label={t('chat.sources.resolutions')}
					className="list-disc space-y-1 pl-5 leading-relaxed text-foreground"
				>
					{sources.entity_resolutions.map((resolution) => (
						<Resolution
							key={`${resolution.mention}-${resolution.entity_id}`}
							resolution={resolution}
						/>
					))}
				</ul>
			)}
		</AnswerCard>
	);
};
