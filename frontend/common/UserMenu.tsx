// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { SelectButton } from '@/common/Button';
import { Icon, IconName } from '@/common/icons';
import { Popover } from '@/common/Popover';
import { SelectButtonTheme } from '@/enums/button';
import { Role } from '@/enums/auth';
import { ThemeChoice } from '@/enums/theme';
import { useMe } from '@/hooks/useMe';
import { useTheme } from '@/hooks/useTheme';
import { t, type TextKey } from '@/lib/i18n';

const ROLE_LABEL: Record<Role, TextKey> = {
	[Role.Admin]: 'common.userMenu.roleAdmin',
	[Role.Editor]: 'common.userMenu.roleEditor',
	[Role.Reader]: 'common.userMenu.roleReader',
};

const THEMES: { choice: ThemeChoice; labelKey: TextKey; icon: IconName }[] = [
	{ choice: ThemeChoice.Light, labelKey: 'common.userMenu.themeLight', icon: IconName.Sun },
	{ choice: ThemeChoice.Dark, labelKey: 'common.userMenu.themeDark', icon: IconName.Moon },
	{ choice: ThemeChoice.System, labelKey: 'common.userMenu.themeSystem', icon: IconName.Monitor },
];

/**
 * Who Hopsworks says is signed in, and the theme, which is the one Hopsworks
 * shows: a choice here is a choice there. Signing in and out happens in Hopsworks.
 */
export const UserMenu = () => {
	const { me } = useMe();
	const theme = useTheme();
	if (me == null) return null;

	return (
		<Popover
			trigger={({ open, toggle }) => (
				<button
					type="button"
					onClick={toggle}
					aria-haspopup="dialog"
					aria-expanded={open}
					aria-label={t('common.userMenu.label')}
					className="flex items-center gap-2.5 rounded-full outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
				>
					<span className="flex size-8 items-center justify-center rounded-full bg-quartz-primary-shade2 text-xs font-semibold text-primary-strong ring-1 ring-border">
						{me.username.charAt(0).toUpperCase()}
					</span>
					<span className="hidden max-w-32 truncate text-xs text-foreground xl:inline">
						{me.username}
					</span>
				</button>
			)}
			panelClassName="w-56 p-1"
		>
			{({ close }) => (
				<>
					<div className="px-1.5 py-1">
						<p className="truncate text-sm font-medium text-foreground">
							{me.username}
						</p>
						<p className="text-xs text-muted-foreground">
							{me.role in ROLE_LABEL ? t(ROLE_LABEL[me.role]) : me.role}
						</p>
					</div>
					<div className="-mx-1 my-1 h-px bg-border" />
					<p className="px-1.5 py-1 text-xs font-medium text-muted-foreground">
						{t('common.userMenu.theme')}
					</p>
					<div role="radiogroup" aria-label={t('common.userMenu.theme')}>
						{THEMES.map(({ choice, labelKey, icon }) => (
							<SelectButton
								key={choice}
								theme={SelectButtonTheme.ListItem}
								role="radio"
								aria-checked={theme.choice === choice}
								onClick={() => {
									theme.setChoice(choice);
									close();
								}}
							>
								<Icon name={icon} />
								<span className="flex-1">{t(labelKey)}</span>
								{theme.choice === choice && (
									<Icon name={IconName.Check} className="text-primary" />
								)}
							</SelectButton>
						))}
					</div>
				</>
			)}
		</Popover>
	);
};
