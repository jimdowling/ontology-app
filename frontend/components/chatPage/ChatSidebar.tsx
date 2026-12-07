// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useCallback, useEffect, useRef, useState } from 'react';
import type { Conversation } from '@/types/chat';
import { Button, SelectButton } from '@/common/Button';
import { INPUT_CLASS } from '@/common/fieldClasses';
import { Size, ButtonTheme, SelectButtonTheme } from '@/enums/button';
import { formatDate } from '@/common/date';
import { Icon, IconName } from '@/common/icons';
import { SkeletonRows } from '@/common/Skeleton';
import { ConfirmModal } from '@/common/modal';
import { PopoverMenu, type PopoverMenuItem } from '@/common/PopoverMenu';
import { Text } from '@/common/Text';
import { t, tx } from '@/lib/i18n';

type ChatSidebarProps = {
	conversations: Conversation[];
	activeId: string | null;
	onSelect: (id: string) => void;
	onNewChat: () => void;
	onRename: (id: string, title: string) => void;
	onDelete: (id: string) => void;
	isOpen: boolean;
	onToggle: () => void;
	sidebarLoading?: boolean;
};

function ConversationItem({
	conv,
	isActive,
	onSelect,
	onRename,
	onDelete,
}: {
	conv: Conversation;
	isActive: boolean;
	onSelect: () => void;
	onRename: (title: string) => void;
	onDelete: () => void;
}) {
	const [editing, setEditing] = useState(false);
	const [confirmDelete, setConfirmDelete] = useState(false);
	const [editValue, setEditValue] = useState(conv.title);
	const inputRef = useRef<HTMLInputElement>(null);

	useEffect(() => {
		if (editing) inputRef.current?.focus();
	}, [editing]);

	const handleRenameSubmit = useCallback(() => {
		const trimmed = editValue.trim();
		if (trimmed && trimmed !== conv.title) {
			onRename(trimmed);
		}
		setEditing(false);
	}, [editValue, conv.title, onRename]);

	if (editing) {
		return (
			<li>
				<form
					onSubmit={(e) => {
						e.preventDefault();
						handleRenameSubmit();
					}}
					className="flex gap-1 px-1 py-1"
				>
					<input
						ref={inputRef}
						value={editValue}
						onChange={(e) => setEditValue(e.target.value)}
						onBlur={handleRenameSubmit}
						onKeyDown={(e) => {
							if (e.key === 'Escape') {
								setEditValue(conv.title);
								setEditing(false);
							}
						}}
						className={INPUT_CLASS}
						aria-label={t('chat.sidebar.nameLabel')}
					/>
				</form>
			</li>
		);
	}

	return (
		<li className="group relative">
			<SelectButton
				theme={SelectButtonTheme.ListItemTwoLine}
				selected={isActive}
				onClick={onSelect}
			>
				<Text text={conv.title} />
				<span className="mt-0.5 block text-xs font-normal text-muted-foreground">
					{formatDate(conv.createdAt)}
				</span>
			</SelectButton>

			<PopoverMenu
				className="absolute top-1 right-1"
				items={[
					{
						label: t('common.actions.rename'),
						icon: <Icon name={IconName.Pencil} />,
						onClick: () => {
							setEditValue(conv.title);
							setEditing(true);
						},
					},
					{
						label: t('common.actions.delete'),
						icon: <Icon name={IconName.Trash} />,
						onClick: () => setConfirmDelete(true),
						danger: true,
					} satisfies PopoverMenuItem,
				]}
				trigger={({ toggle }) => (
					<Button
						theme={ButtonTheme.IconNeutral}
						size={Size.SMALL}
						iconOnly
						type="button"
						onClick={toggle}
						aria-label={t('chat.sidebar.options')}
					>
						<Icon name={IconName.DotsVertical} />
					</Button>
				)}
			/>

			<ConfirmModal
				open={confirmDelete}
				title={t('chat.sidebar.deleteTitle')}
				message={tx('chat.sidebar.deleteMessage', {
					title: <span className="font-medium text-foreground">{conv.title}</span>,
				})}
				onConfirm={() => {
					setConfirmDelete(false);
					onDelete();
				}}
				onCancel={() => setConfirmDelete(false)}
			/>
		</li>
	);
}

export const ChatSidebar = ({
	conversations,
	activeId,
	onSelect,
	onNewChat,
	onRename,
	onDelete,
	isOpen,
	onToggle,
	sidebarLoading = false,
}: ChatSidebarProps) => {
	return (
		<>
			{isOpen && (
				<div
					className="fixed inset-0 z-40 bg-black/10 supports-backdrop-filter:backdrop-blur-xs lg:hidden"
					onClick={onToggle}
					aria-hidden
				/>
			)}

			{/* The conversations, as the Hopsworks side navigation lists items: a
			    panel beside the chat on a wide window, a drawer on a narrow one. */}
			<aside
				aria-label={t('chat.sidebar.conversations')}
				className={`fixed inset-y-0 left-0 z-50 flex w-72 flex-col border-r border-sidebar-border bg-sidebar transition-transform duration-200 lg:static lg:z-auto lg:w-64 lg:translate-x-0 ${
					isOpen ? 'translate-x-0' : '-translate-x-full'
				}`}
			>
				<div className="flex shrink-0 flex-col gap-2 p-3">
					<Button
						theme={ButtonTheme.Secondary}
						size={Size.REGULAR}
						type="button"
						onClick={onNewChat}
						full
					>
						<Icon name={IconName.Plus} />
						{t('chat.sidebar.newChat')}
					</Button>
				</div>
				<p className="px-4 pb-1 text-xs font-medium text-muted-foreground">
					{t('chat.sidebar.conversations')}
				</p>
				<nav
					className="min-h-0 flex-1 overflow-y-auto px-2 pb-3"
					aria-label={t('chat.sidebar.list')}
				>
					{sidebarLoading ? (
						<div className="py-2" role="status" aria-label={t('chat.sidebar.loading')}>
							<SkeletonRows rows={8} />
						</div>
					) : conversations.length === 0 ? (
						<p className="px-2 py-2 text-xs text-muted-foreground">
							{t('chat.sidebar.empty')}
						</p>
					) : (
						<ul className="flex flex-col gap-0.5">
							{conversations.map((conv) => (
								<ConversationItem
									key={conv.id}
									conv={conv}
									isActive={activeId === conv.id}
									onSelect={() => onSelect(conv.id)}
									onRename={(title) => onRename(conv.id, title)}
									onDelete={() => onDelete(conv.id)}
								/>
							))}
						</ul>
					)}
				</nav>
			</aside>
		</>
	);
};
