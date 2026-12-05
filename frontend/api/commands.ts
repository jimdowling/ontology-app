// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { requests } from './requests';
import type { CommandTab } from '@/enums/commands';
import type { CommandOutcome, CommandPreview } from '@/types/commands';

export const commandsApi = {
	/** What a command would change; writes nothing. */
	interpret: (tab: CommandTab, command: string, processId?: string | null) =>
		requests.post<CommandPreview>('commands/interpret', {
			tab,
			command,
			process_id: processId ?? null,
		}),
	/** Writes the operations of the preview the server holds under `preview`, in one write of the ontology. */
	apply: (tab: CommandTab, preview: string) =>
		requests.post<CommandOutcome>('commands/apply', { tab, preview }),
};
