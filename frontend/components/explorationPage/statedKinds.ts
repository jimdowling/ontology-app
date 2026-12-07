// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { IconName } from '@/common/icons';
import type { TextKey } from '@/lib/i18n';
import type { ExplorationStatedNode } from '@/types/exploration';

/** The icon and name of each kind of node documents add to the Semantic layer. */
export const STATED_KIND_INFO: Record<
	ExplorationStatedNode['nodeType'],
	{ icon: IconName; titleKey: TextKey }
> = {
	role: { icon: IconName.User, titleKey: 'exploration.kind.role' },
	system: { icon: IconName.Connection, titleKey: 'exploration.kind.system' },
	businessRule: { icon: IconName.Lightning, titleKey: 'exploration.kind.businessRule' },
	document: { icon: IconName.Copy, titleKey: 'exploration.kind.document' },
	table: { icon: IconName.Table, titleKey: 'exploration.kind.table' },
	column: { icon: IconName.Column, titleKey: 'exploration.kind.column' },
	schema: { icon: IconName.Schema, titleKey: 'exploration.kind.schema' },
};

/** A document graph node's label as the Semantic layer's node type. */
export const STATED_NODE_TYPE: Record<string, ExplorationStatedNode['nodeType'] | 'term'> = {
	Term: 'term',
	Role: 'role',
	System: 'system',
	BusinessRule: 'businessRule',
	Document: 'document',
	Table: 'table',
	Column: 'column',
	Schema: 'schema',
};
