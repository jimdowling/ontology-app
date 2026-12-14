// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

/** The views and pages a command can change. */
export enum CommandTab {
	Taxonomy = 'taxonomy',
	Processes = 'processes',
	Terms = 'terms',
	Analysis = 'analysis',
}

/** What became of a command of the chat. */
export enum CommandState {
	/** Its preview waits for Apply or Cancel. */
	Proposed = 'proposed',
	/** Its write is being made; neither Apply nor Cancel takes it meanwhile. */
	Applying = 'applying',
	Applied = 'applied',
	/**
	 * Its write was made and the app stopped before it recorded whether the graph accepted it:
	 * the member looks at the view before asking again.
	 */
	Unknown = 'unknown',
	Cancelled = 'cancelled',
	/** It planned nothing, as a question that was answered does, or the apply refused it. */
	Refused = 'refused',
	/** An object it read changed before the apply. */
	Stale = 'stale',
	/** Its preview was not held any more: 15 minutes passed, or the app restarted. Nothing was written. */
	Expired = 'expired',
}
