// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router';

import { agentChatApi, type AgentChatStatus } from '@/api/agentChat';
import { Spinner } from '@/common/Spinner';
import { t } from '@/lib/i18n';
import { AgentChat } from './AgentChat';
import { ChatView } from './ChatView';

/**
 * The Chat page: the chat of the system's agent deployment where the app
 * serves it, else the app's own. A link to a kept conversation (an answer on
 * the dashboard, an answer the agent linked) opens that conversation as the
 * app kept it, to read.
 */
export const ChatPage = () => {
	const [searchParams] = useSearchParams();
	const focus = searchParams.get('focus')?.trim() || null;
	// undefined while asked; null when the app could not say.
	const [status, setStatus] = useState<AgentChatStatus | null | undefined>(undefined);

	useEffect(() => {
		let active = true;
		void agentChatApi.status().then((res) => {
			if (active) setStatus(res.error ? null : res);
		});
		return () => {
			active = false;
		};
	}, []);

	if (status === undefined) {
		return (
			<div className="flex h-full items-center justify-center">
				<Spinner aria-label={t('common.spinner.loading')} className="size-6 text-primary" />
			</div>
		);
	}
	const page = status?.enabled ? status.page : null;
	if (page == null) return <ChatView />;
	if (focus != null) return <ChatView readOnly />;
	return <AgentChat page={page} ask={searchParams.get('ask')?.trim() || null} />;
};
