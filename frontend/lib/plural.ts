// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

/**
 * A count and its noun, singular only for 1: `1 file`, `0 files`, `1,200 files`.
 * `many` is for a plural not made by adding an s.
 */
export const plural = (count: number, one: string, many = `${one}s`): string =>
	`${count.toLocaleString('en')} ${count === 1 ? one : many}`;
