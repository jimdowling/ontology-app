// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { getLanguage, t } from '@/lib/i18n';

export type DateInput = string | number | Date;

/** How much of a moment `formatDate` writes, each in the app's language's order and words. */
export type DateStyle = 'date' | 'dateTime' | 'dateTimeSeconds' | 'dateTimeZone' | 'time';

const DAY: Intl.DateTimeFormatOptions = { year: 'numeric', month: 'short', day: 'numeric' };
const CLOCK: Intl.DateTimeFormatOptions = { hour: '2-digit', minute: '2-digit' };

const STYLES: Record<DateStyle, Intl.DateTimeFormatOptions> = {
	date: DAY,
	dateTime: { ...DAY, ...CLOCK },
	dateTimeSeconds: { ...DAY, ...CLOCK, second: '2-digit' },
	dateTimeZone: { ...DAY, ...CLOCK, timeZoneName: 'short' },
	time: CLOCK,
};

/** A moment as the app's language writes it; a value that is no date is returned as given. */
export const formatDate = (value: DateInput, style: DateStyle = 'date'): string => {
	const date = new Date(value);
	if (Number.isNaN(date.getTime())) return String(value);
	return new Intl.DateTimeFormat(getLanguage(), STYLES[style]).format(date);
};

/** A local month as `2026-12`, for a file name. */
export const monthStamp = (value: DateInput): string => {
	const date = new Date(value);
	return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`;
};

/** A duration as `45s`, `3m 12s` or `2h 05m`; a negative one reads as `0s`. */
export const formatElapsed = (ms: number): string => {
	const seconds = Math.max(0, Math.floor(ms / 1000));
	if (seconds < 60) return t('common.elapsed.seconds', { seconds });
	const minutes = Math.floor(seconds / 60);
	if (minutes < 60) return t('common.elapsed.minutes', { minutes, seconds: seconds % 60 });
	return t('common.elapsed.hours', {
		hours: Math.floor(minutes / 60),
		minutes: String(minutes % 60).padStart(2, '0'),
	});
};
