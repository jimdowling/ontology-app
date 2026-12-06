// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import {
	createContext,
	useCallback,
	useContext,
	useEffect,
	useMemo,
	useState,
	type ReactNode,
} from 'react';
import { useLocation } from 'react-router';
import type { BreadcrumbItem } from '@/common/Breadcrumbs';
import { t, type TextKey } from '@/lib/i18n';

const SECTION_LABELS: Record<string, TextKey> = {
	'/chat': 'common.nav.chat',
	'/discovery': 'common.nav.discovery',
	'/terms': 'common.nav.terms',
	'/analysis': 'common.nav.analysis',
	'/exploration': 'common.nav.exploration',
	'/data': 'common.nav.data',
	'/analytics': 'common.nav.analytics',
	'/settings': 'common.nav.settings',
};

const SETTINGS_SECTION_LABELS: Record<string, TextKey> = {
	sources: 'common.settingsNav.sources',
	tags: 'common.settingsNav.tags',
	rules: 'common.settingsNav.rules',
	'semantic-input': 'common.settingsNav.semanticInput',
	'semantic-compilation': 'common.settingsNav.semanticCompilation',
	pii: 'common.settingsNav.pii',
	'agent-settings': 'common.settingsNav.agent',
	language: 'common.settingsNav.language',
	cypher: 'common.settingsNav.cypher',
};

const EMPTY_TRAIL: BreadcrumbItem[] = [];

const sectionForPath = (path: string): BreadcrumbItem | null => {
	const href = Object.keys(SECTION_LABELS).find(
		(prefix) => path === prefix || path.startsWith(`${prefix}/`),
	);
	const label = href == null ? undefined : SECTION_LABELS[href];
	return href != null && label != null ? { label: t(label), href } : null;
};

const crumbsForPath = (path: string): BreadcrumbItem[] => {
	const section = sectionForPath(path);
	if (section == null) return EMPTY_TRAIL;
	if (section.href !== '/settings') return [section];

	const slug = path.split('/')[2];
	const label = slug == null ? undefined : SETTINGS_SECTION_LABELS[slug];
	return label == null ? [section] : [section, { label: t(label), href: `/settings/${slug}` }];
};

const trailKey = (items: BreadcrumbItem[]): string =>
	items.map((item) => `${item.label}\u0000${item.href ?? ''}`).join('\u0001');

type BreadcrumbContextValue = {
	items: BreadcrumbItem[];
	setTrail: (items: BreadcrumbItem[]) => void;
	rightSlot: ReactNode;
	setRightSlot: (node: ReactNode) => void;
};

const BreadcrumbContext = createContext<BreadcrumbContextValue>({
	items: EMPTY_TRAIL,
	setTrail: () => {},
	rightSlot: null,
	setRightSlot: () => {},
});

export const BreadcrumbProvider = ({ children }: { children: ReactNode }) => {
	const { pathname } = useLocation();
	const [prevPath, setPrevPath] = useState(pathname);
	const [trail, setTrailRaw] = useState<BreadcrumbItem[]>(EMPTY_TRAIL);
	const [rightSlot, setRightSlotRaw] = useState<ReactNode>(null);

	const setRightSlot = useCallback((node: ReactNode) => setRightSlotRaw(node), []);

	const setTrail = useCallback((next: BreadcrumbItem[]) => {
		setTrailRaw((prev) => (trailKey(prev) === trailKey(next) ? prev : next));
	}, []);

	if (pathname !== prevPath) {
		setTrailRaw(EMPTY_TRAIL);
		setPrevPath(pathname);
	}

	const items = useMemo(() => [...crumbsForPath(pathname), ...trail], [pathname, trail]);

	const value = useMemo(
		() => ({ items, setTrail, rightSlot, setRightSlot }),
		[items, setTrail, rightSlot, setRightSlot],
	);

	return <BreadcrumbContext.Provider value={value}>{children}</BreadcrumbContext.Provider>;
};

export const useBreadcrumbs = () => useContext(BreadcrumbContext);

export const useBreadcrumbTrail = (items: BreadcrumbItem[]) => {
	const { setTrail } = useBreadcrumbs();

	useEffect(() => {
		setTrail(items);
	});

	useEffect(() => () => setTrail(EMPTY_TRAIL), [setTrail]);
};
