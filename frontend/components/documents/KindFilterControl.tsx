// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { tabClass } from '@/common/Tabs';
import { KindFilter } from '@/enums/documents';
import { TabsVariant } from '@/enums/tabs';

const LABEL: Record<KindFilter, string> = {
	[KindFilter.All]: 'All',
	[KindFilter.Glossary]: 'Glossary',
	[KindFilter.Guide]: 'Guide',
	[KindFilter.Other]: 'Other',
};

type KindFilterControlProps = {
	value: KindFilter;
	onChange: (filter: KindFilter) => void;
};

/** All, Glossary, Guide or Other: which documents the views beside it show. */
export const KindFilterControl = ({ value, onChange }: KindFilterControlProps) => (
	<div
		role="group"
		aria-label="Show the documents read as"
		className="inline-flex h-8 w-fit max-w-full items-center overflow-x-auto rounded-lg border border-border bg-muted p-[3px]"
	>
		{Object.values(KindFilter).map((filter) => (
			<button
				key={filter}
				type="button"
				aria-pressed={value === filter}
				onClick={() => onChange(filter)}
				className={tabClass(value === filter, TabsVariant.Segmented)}
			>
				{LABEL[filter]}
			</button>
		))}
	</div>
);
