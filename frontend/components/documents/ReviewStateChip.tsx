// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { Badge } from '@/common/Badge';
import { BadgeVariant } from '@/enums/badge';
import { ReviewState } from '@/enums/documents';
import { t, type TextKey } from '@/lib/i18n';

const REVIEW_STATE_LABEL: Record<ReviewState, TextKey> = {
	[ReviewState.Extracted]: 'documents.review.extracted',
	[ReviewState.Certified]: 'documents.review.certified',
	[ReviewState.Rejected]: 'documents.review.rejected',
};

/** A review state as it is named on screen; an unknown one as it is. */
export const reviewStateLabel = (state: ReviewState): string => {
	const key = REVIEW_STATE_LABEL[state];
	return key != null ? t(key) : state;
};

const VARIANT: Record<ReviewState, BadgeVariant> = {
	[ReviewState.Certified]: BadgeVariant.Success,
	[ReviewState.Extracted]: BadgeVariant.Secondary,
	[ReviewState.Rejected]: BadgeVariant.Fail,
};

/** The review state of a statement a document made, for everyone to see. */
export const ReviewStateChip = ({ state }: { state: ReviewState }) => (
	<Badge variant={VARIANT[state] ?? BadgeVariant.Secondary}>{reviewStateLabel(state)}</Badge>
);
