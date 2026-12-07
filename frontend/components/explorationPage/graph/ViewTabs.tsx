// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { Icon, IconName } from '@/common/icons';
import { Tab, TabList } from '@/common/Tabs';
import { ExplorationLayer } from '@/enums/exploration';
import { TabsVariant } from '@/enums/tabs';
import { t, type TextKey } from '@/lib/i18n';

const VIEWS: { view: ExplorationLayer; labelKey: TextKey; icon: IconName }[] = [
	{
		view: ExplorationLayer.Semantic,
		labelKey: 'exploration.views.semantic',
		icon: IconName.Terms,
	},
	{ view: ExplorationLayer.Data, labelKey: 'exploration.views.data', icon: IconName.Database },
	{
		view: ExplorationLayer.Taxonomy,
		labelKey: 'exploration.views.taxonomy',
		icon: IconName.Schema,
	},
	{
		view: ExplorationLayer.Processes,
		labelKey: 'exploration.views.processes',
		icon: IconName.Exploration,
	},
];

type ViewTabsProps = {
	layer: ExplorationLayer;
	/** The document views offered (`documentViews`); the two layers always are. */
	offered: ExplorationLayer[];
	onChange: (view: ExplorationLayer) => void;
};

/**
 * The Exploration page's views when the system has documents or a document
 * view is offered; `ViewToggle` otherwise.
 */
export const ViewTabs = ({ layer, offered, onChange }: ViewTabsProps) => (
	<TabList label={t('exploration.views.label')} variant={TabsVariant.Segmented}>
		{VIEWS.filter(
			({ view }) =>
				view === ExplorationLayer.Semantic ||
				view === ExplorationLayer.Data ||
				offered.includes(view),
		).map(({ view, labelKey, icon }) => (
			<Tab
				key={view}
				variant={TabsVariant.Segmented}
				selected={layer === view}
				onClick={() => onChange(view)}
			>
				<Icon name={icon} />
				{t(labelKey)}
			</Tab>
		))}
	</TabList>
);
