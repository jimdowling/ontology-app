// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { cleanup, screen } from '@testing-library/react';
import { Route, Routes, useLocation } from 'react-router';
import { afterEach, describe, expect, it } from 'vitest';

import { Permission } from '@/enums/auth';
import { ADMIN, EDITOR, READER, renderWithMe } from '@/test/renderWithMe';
import type { Me } from '@/types/auth';
import {
	RequireAdmin,
	RequirePermission,
	SettingsDocumentsRedirect,
	SettingsIndex,
} from './routes';

const renderAt = (path: string, me: Me) =>
	renderWithMe(
		<Routes>
			<Route path="/" element={<p>home</p>} />
			<Route
				path="/settings"
				element={
					<RequireAdmin>
						<p>settings</p>
					</RequireAdmin>
				}
			/>
			<Route
				path="/chat"
				element={
					<RequirePermission permission={Permission.ChatUse}>
						<p>chat</p>
					</RequirePermission>
				}
			/>
		</Routes>,
		me,
		path,
	);

afterEach(cleanup);

describe('route guards', () => {
	it('lets an admin into settings', () => {
		renderAt('/settings', ADMIN);
		expect(screen.getByText('settings')).toBeTruthy();
	});

	it('sends an editor away from settings', () => {
		renderAt('/settings', EDITOR);
		expect(screen.getByText('home')).toBeTruthy();
	});

	it('lets an editor chat', () => {
		renderAt('/chat', EDITOR);
		expect(screen.getByText('chat')).toBeTruthy();
	});

	it('sends a reader away from chat', () => {
		renderAt('/chat', READER);
		expect(screen.queryByText('chat')).toBeNull();
		expect(screen.getByText('home')).toBeTruthy();
	});
});

const Where = () => {
	const { pathname, search } = useLocation();
	return <p>{`at ${pathname}${search}`}</p>;
};

const landing = (path: string, me: Me = READER) => {
	renderWithMe(
		<Routes>
			<Route path="/settings">
				<Route index element={<SettingsIndex />} />
				<Route path="sources" element={<Where />} />
				<Route path="context" element={<Where />} />
				<Route path="cypher" element={<Where />} />
				<Route path="documents" element={<SettingsDocumentsRedirect />} />
				<Route path="documents/:documentId" element={<SettingsDocumentsRedirect />} />
			</Route>
			<Route path="/data" element={<Where />} />
		</Routes>,
		me,
		path,
	);
	return screen.getByText(/^at /).textContent;
};

describe('Settings > Documents, moved to Data > Documents', () => {
	it('sends its links to the same place under Data', () => {
		expect(landing('/settings/documents')).toBe('at /data?view=documents');
		cleanup();
		expect(landing('/settings/documents?tab=items')).toBe('at /data?view=documents&tab=items');
		cleanup();
		expect(landing('/settings/documents?document=doc-glossary')).toBe(
			'at /data?view=documents&tab=files&file=doc-glossary',
		);
		cleanup();
		expect(landing('/settings/documents/doc-glossary?kind=glossary')).toBe(
			'at /data?view=documents&tab=files&kind=glossary&file=doc-glossary',
		);
	});

	it('opens Settings on what a member may see there, else on Data > Documents', () => {
		expect(landing('/settings', ADMIN)).toBe('at /settings/sources');
		cleanup();
		expect(landing('/settings', EDITOR)).toBe('at /settings/context');
		cleanup();
		expect(
			landing('/settings', {
				...READER,
				permissions: [...READER.permissions, Permission.CypherQuery],
			}),
		).toBe('at /settings/cypher');
		cleanup();
		expect(landing('/settings', READER)).toBe('at /data?view=documents');
	});
});
