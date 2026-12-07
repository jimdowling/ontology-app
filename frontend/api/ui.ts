// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { requests } from './requests';
import type { UiMessages } from '@/types/ui';

export const uiApi = {
	messages: () => requests.get<UiMessages>('ui/messages'),
};
