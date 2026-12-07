// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { RuleTester } from 'eslint';
import tseslint from 'typescript-eslint';
import { describe, it } from 'vitest';

import { noLiteralUiText } from './no-literal-ui-text.mjs';

RuleTester.describe = describe;
RuleTester.it = it;
RuleTester.itOnly = it.only;

const tester = new RuleTester({
	languageOptions: {
		parser: tseslint.parser,
		parserOptions: { ecmaFeatures: { jsx: true } },
	},
});

const literal = { messageId: 'literal' };

tester.run('no-literal-ui-text', noLiteralUiText, {
	valid: [
		"const View = () => <p>{t('orders.title')}</p>;",
		'const View = () => <p className="flex items-center" data-testid="orders">{count} · {\'—\'}</p>;',
		'const View = () => <input type="text" placeholder={t(\'orders.search\')} />;',
		"const LABEL = { [State.Open]: 'orders.state.open' };",
		"const ITEMS = [{ label: 'orders.nav.open', href: '/orders' }];",
		"if (status === 'Order is closed') close();",
		"throw new Error('The order could not be read');",
		"console.warn('Order sync failed, retrying');",
		"const query = 'MATCH (o:Order) RETURN o';",
		"const kind = 'Term';",
		"type Kind = 'Open order' | 'Closed order';",
		"const View = () => { const label = t('orders.title'); return <p>{label}</p>; };",
	],
	invalid: [
		{ code: 'const View = () => <p>Orders of the week</p>;', errors: [literal] },
		{ code: 'const View = () => <button aria-label="Close order" />;', errors: [literal] },
		{
			code: 'const View = () => <input placeholder={`Search ${n} orders`} />;',
			errors: [literal],
		},
		{
			code: "const View = () => <Modal confirmLabel={busy ? 'Saving' : 'Save'} />;",
			errors: [literal, literal],
		},
		{
			code: "const View = () => <p>{open ? 'Open' : 'Closed'}</p>;",
			errors: [literal, literal],
		},
		{ code: "notify.success('Order saved');", errors: [literal] },
		{ code: "const columns = [{ header: 'Customer' }];", errors: [literal] },
		{ code: "const LABEL = { [State.Open]: 'Open' };", errors: [literal] },
		{ code: "const message = 'The order was not saved';", errors: [literal] },
		{
			code: "const TITLE = t('orders.title');",
			errors: [{ messageId: 'moduleLoad' }],
		},
	],
});
