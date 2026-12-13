// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router';

import { Button } from '@/common/Button';
import { EmptyState } from '@/common/EmptyState';
import { Size, ButtonTheme } from '@/enums/button';
import { EmptyStateVariant } from '@/enums/emptyState';
import { Icon, IconName } from '@/common/icons';
import { PageHeader } from '@/common/PageHeader';
import { InfiniteScroll } from '@/common/InfiniteScroll';
import { PopoverMenu } from '@/common/PopoverMenu';
import { SearchInput } from '@/common/SearchInput';
import { SkeletonCard } from '@/common/Skeleton';
import { Text } from '@/common/Text';
import { Toggle } from '@/common/Toggle';
import { notify } from '@/common/notifier';
import { TextVariant } from '@/enums/text';
import { CommandPanel } from '@/components/commands/CommandPanel';
import { AnalysisBulkAction, AnalysisState } from '@/enums/analysis';
import { CommandTab } from '@/enums/commands';
import { analyses } from '@/api/analyses';
import type { CustomAnalysis } from '@/types/analysis';
import { Permission } from '@/enums/auth';
import { useMe } from '@/hooks/useMe';
import { useDebouncedValue } from '@/hooks/useDebouncedValue';
import { DEFAULT_PAGE_SIZE, useInfiniteList } from '@/hooks/useInfiniteList';
import { t } from '@/lib/i18n';
import { CompactAnalysisList } from './CompactAnalysisList';
import { PUBLICATION_MESSAGE, SuggestionBadge, SuggestionQuery } from './SuggestionDetails';

export type AnalysisViewProps = Record<string, never>;

const SKELETON_CARD_HEIGHT = 184;
const SKELETON_CARD_GAP = 16;
const LOADING_AREA_RESERVED_HEIGHT = 112;
const MAX_LOADING_SKELETON_COUNT = 4;

const getLoadingSkeletonCount = () =>
	Math.max(
		1,
		Math.min(
			MAX_LOADING_SKELETON_COUNT,
			Math.floor(
				(window.innerHeight - LOADING_AREA_RESERVED_HEIGHT + SKELETON_CARD_GAP) /
					(SKELETON_CARD_HEIGHT + SKELETON_CARD_GAP),
			),
		),
	);

export const AnalysisView = () => {
	const canManage = useMe().can(Permission.AnalysisManage);
	const [searchParams] = useSearchParams();
	const focusId = searchParams.get('focus');
	const [searchQuery, setSearchQuery] = useState('');
	const debouncedSearchQuery = useDebouncedValue(searchQuery.trim(), 1000);
	const [hasLoaded, setHasLoaded] = useState(false);
	const [loadingSkeletonCount, setLoadingSkeletonCount] = useState(3);
	const [detailed, setDetailed] = useState(false);

	const [deciding, setDeciding] = useState<string | null>(null);

	useEffect(() => {
		const updateLoadingSkeletonCount = () => setLoadingSkeletonCount(getLoadingSkeletonCount());

		updateLoadingSkeletonCount();
		window.addEventListener('resize', updateLoadingSkeletonCount);

		return () => window.removeEventListener('resize', updateLoadingSkeletonCount);
	}, []);

	const fetchAnalysesPage = useCallback(
		async (skip: number, limit: number) => {
			const params = {
				...(debouncedSearchQuery ? { query: debouncedSearchQuery } : {}),
				skip,
				limit,
			};
			const res = await analyses.list(params);
			if (res.error) return { error: res.message ?? t('analysis.list.loadFailed') };
			setHasLoaded(true);
			return {
				items: res.data ?? [],
				total: res.total ?? 0,
			};
		},
		[debouncedSearchQuery],
	);

	const {
		items,
		setItems,
		isLoading: loading,
		isLoadingMore,
		error,
		hasMore,
		loadMore,
		reload,
		removeItems,
	} = useInfiniteList(fetchAnalysesPage, {
		pageSize: DEFAULT_PAGE_SIZE,
		itemKey: (item) => item.id,
	});

	useEffect(() => {
		// `error` stops this as it stops `InfiniteScroll`'s sentinel: a failed
		// page leaves `hasMore` true and clears `isLoadingMore`, and `loadMore`
		// clears the error before retrying, so without the guard a server that
		// keeps failing is retried in a loop. The Retry control owns that.
		if (focusId == null || loading || isLoadingMore || !hasMore || error != null) return;
		if (items.some((item) => item.id === focusId)) return;
		loadMore();
	}, [focusId, items, loading, isLoadingMore, hasMore, error, loadMore]);

	useEffect(() => {
		if (focusId == null || loading) return;
		document
			.getElementById(`analysis-${focusId}`)
			?.scrollIntoView({ block: 'center', behavior: 'smooth' });
	}, [focusId, items, loading, detailed]);

	/** A rejected question leaves the list; a certified one is shown as it now stands. */
	const applyDecided = (action: AnalysisBulkAction, decided: CustomAnalysis[]) => {
		const byId = new Map(decided.map((analysis) => [analysis.id, analysis]));
		if (action === AnalysisBulkAction.Reject) removeItems((analysis) => byId.has(analysis.id));
		else setItems((prev) => prev.map((analysis) => byId.get(analysis.id) ?? analysis));
	};

	const handleDecision = async (item: CustomAnalysis, certify: boolean) => {
		setDeciding(item.id);
		const res = certify ? await analyses.certify(item.id) : await analyses.reject(item.id);
		setDeciding(null);
		if (res.error) {
			notify.error(
				certify ? t('analysis.decision.notCertified') : t('analysis.decision.notRejected'),
				res.message,
			);
			return;
		}
		notify.success(
			certify ? t('analysis.decision.certified') : t('analysis.decision.rejected'),
			PUBLICATION_MESSAGE[res.data.publication],
		);
		applyDecided(certify ? AnalysisBulkAction.Certify : AnalysisBulkAction.Reject, [
			res.data.analysis,
		]);
	};

	const menuItems = (a: CustomAnalysis) => {
		const busy = deciding === a.id;
		return [
			...(a.state === AnalysisState.Certified
				? []
				: [
						{
							label: t('analysis.actions.certify'),
							icon: <Icon name={IconName.Certification} className="h-3.5 w-3.5" />,
							onClick: () => void handleDecision(a, true),
							disabled: busy,
						},
					]),
			{
				label: t('analysis.actions.reject'),
				icon: <Icon name={IconName.Close} className="h-3.5 w-3.5" />,
				onClick: () => void handleDecision(a, false),
				disabled: busy,
			},
		];
	};

	return (
		<div className="flex h-full w-full flex-col bg-background">
			<PageHeader
				title={t('analysis.page.title')}
				icon={IconName.ChartBar}
				description={t('analysis.page.description')}
			/>

			<div className="flex min-h-0 flex-1">
				<InfiniteScroll
					className="min-w-0 flex-1 px-6 py-6"
					onLoadMore={loadMore}
					isLoading={isLoadingMore}
					hasMore={hasMore}
					error={items.length > 0 ? error : null}
				>
					{hasLoaded && (
						<div className="mb-6 flex flex-wrap items-center gap-x-5 gap-y-2">
							<SearchInput
								value={searchQuery}
								onChange={setSearchQuery}
								placeholder={t('analysis.list.searchPlaceholder')}
								aria-label={t('analysis.list.searchLabel')}
								className="min-w-64 flex-1"
							/>
							<div className="flex items-center gap-2 text-sm text-foreground">
								<Toggle
									checked={detailed}
									onChange={setDetailed}
									aria-label={t('analysis.list.detailed')}
								/>
								{t('analysis.list.detailed')}
							</div>
						</div>
					)}

					{loading && (
						<div
							className="flex min-h-[calc(100dvh-7rem)] flex-col gap-4"
							role="status"
							aria-label={t('analysis.list.loading')}
						>
							{Array.from({ length: loadingSkeletonCount }).map((_, index) => (
								<SkeletonCard key={index} rows={4} />
							))}
						</div>
					)}

					{!loading && error != null && items.length === 0 && (
						<div className="mx-auto max-w-lg rounded-lg border border-destructive/30 bg-card px-8 py-10 text-center shadow-xl dark:shadow-none">
							<h2 className="text-lg font-semibold tracking-tight text-destructive-foreground">
								{t('analysis.list.loadErrorTitle')}
							</h2>
							<pre className="mt-4 max-w-full overflow-x-auto rounded-lg border border-destructive/20 bg-destructive/10 p-3 text-left text-xs text-destructive-foreground/80">
								{error}
							</pre>
							{/* `reload`, not `loadMore`: a failed first page leaves
						    nothing fetched, so `loadMore` sees the list as ended
						    and returns without asking for anything. */}
							<div className="mt-4 flex justify-center">
								<Button
									theme={ButtonTheme.Secondary}
									size={Size.SMALL}
									type="button"
									onClick={reload}
								>
									{t('common.actions.retry')}
								</Button>
							</div>
						</div>
					)}

					{!loading && error == null && items.length === 0 && (
						<EmptyState
							variant={EmptyStateVariant.Borderless}
							title={
								debouncedSearchQuery
									? t('analysis.list.emptySearch')
									: t('analysis.list.empty')
							}
						/>
					)}

					{!loading && items.length > 0 && !detailed && (
						<CompactAnalysisList
							key={debouncedSearchQuery}
							analyses={items}
							canManage={canManage}
							focusId={focusId}
							onDecided={applyDecided}
						/>
					)}

					{!loading && items.length > 0 && detailed && (
						<ul className="flex flex-col gap-4">
							{items.map((a) => (
								<li
									key={a.id}
									id={`analysis-${a.id}`}
									className={`rounded-lg border bg-card p-5 shadow-sm ${
										a.id === focusId
											? 'border-primary ring-2 ring-primary/30'
											: 'border-border'
									}`}
								>
									<div className="flex items-start justify-between gap-3">
										<div className="flex min-w-0 flex-1 items-center gap-2">
											<Icon
												name={IconName.ChartBar}
												className="h-4 w-4 shrink-0 text-foreground"
											/>
											<Text
												as="h2"
												text={a.name}
												variant={TextVariant.CardTitle}
												fill
											/>
											<SuggestionBadge state={a.state} />
										</div>
										{canManage && (
											<PopoverMenu
												className="shrink-0"
												items={menuItems(a)}
												trigger={({ toggle }) => (
													<Button
														theme={ButtonTheme.IconNeutral}
														size={Size.SMALL}
														iconOnly
														type="button"
														onClick={toggle}
														aria-label={t('analysis.list.actionsFor', {
															name: a.name,
														})}
													>
														<Icon
															name={IconName.DotsVertical}
															className="h-4 w-4"
														/>
													</Button>
												)}
											/>
										)}
									</div>
									{a.description != null && a.description.trim() !== '' && (
										<div className="mt-2">
											<Text
												as="p"
												text={a.description}
												lines={3}
												variant={TextVariant.Body}
											/>
										</div>
									)}
									{a.structured_query != null && (
										<SuggestionQuery
											query={a.structured_query}
											className="mt-4"
										/>
									)}
								</li>
							))}
						</ul>
					)}
				</InfiniteScroll>
				{canManage && (
					<div className="flex shrink-0 py-6 pr-6">
						<CommandPanel tab={CommandTab.Analysis} onApplied={reload} />
					</div>
				)}
			</div>
		</div>
	);
};
