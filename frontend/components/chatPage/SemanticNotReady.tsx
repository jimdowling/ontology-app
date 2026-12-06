// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { EmptyState } from '@/common/EmptyState';
import { Icon, IconName } from '@/common/icons';
import { EmptyStateVariant } from '@/enums/emptyState';
import { t } from '@/lib/i18n';

// Blocks the chat conversation area when the semantic layer hasn't been
// calculated yet: the agent can't answer questions without it.
export const SemanticNotReady = () => (
	<EmptyState
		variant={EmptyStateVariant.Welcome}
		illustration={<Icon name={IconName.Logo} className="size-8 text-primary" aria-hidden />}
		title={t('chat.semanticNotReady.title')}
		description={t('chat.semanticNotReady.description')}
	/>
);
