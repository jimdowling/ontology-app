// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

/** Where a suggested analysis stands. */
export enum AnalysisState {
	Suggested = 'suggested',
	Certified = 'certified',
	Rejected = 'rejected',
}

/** Whether the compile job that publishes a certify or a reject started. */
export enum SuggestionPublication {
	Started = 'started',
	/** A run already queued or running publishes it if it has not passed its database. */
	JobActive = 'job_active',
	NotStarted = 'not_started',
}

/** What `POST custom-analyses/bulk` does to each question asked. */
export enum AnalysisBulkAction {
	Certify = 'certify',
	Reject = 'reject',
}
