// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

/**
 * Keeps the catalog complete: text a member would see, written in the code
 * instead of taken from the catalog (`lib/i18n`), is reported. That is JSX
 * text; a string rendered as a JSX child; a string given to an attribute or
 * property that shows text (`title`, `aria-label`, `placeholder`, `label`,
 * `*Label`, `*Message`, ...); a capitalised value of a map keyed by an enum;
 * a string given to `notify`; and, anywhere else, a string that reads as a
 * sentence. A string compared against, thrown, logged or used as a type is
 * not text. It also reports `t()` at module load, which runs before the
 * catalog is read.
 */

const LETTER = /\p{L}/u;
// A capitalised word followed by more words: "Saved the tag", "Run it, then ...".
const SENTENCE = /^\s*\p{Lu}\p{Ll}+[\s,.:;!?…]+\p{L}/u;
const CAPITALISED = /^\s*\p{Lu}\p{Ll}/u;
// A catalog key, `<namespace>.<place>.<meaning>`, which is not itself text.
const KEY = /^[a-z]+(\.[A-Za-z0-9]+){2,}$/;

const TEXT_NAMES = new Set([
	'alt',
	'aria-description',
	'aria-label',
	'aria-placeholder',
	'aria-roledescription',
	'aria-valuetext',
	'caption',
	'description',
	'empty',
	'header',
	'heading',
	'help',
	'hint',
	'label',
	'message',
	'placeholder',
	'subtitle',
	'summary',
	'text',
	'title',
	'tooltip',
]);
const TEXT_SUFFIX =
	/(Label|Message|Text|Title|Description|Placeholder|Tooltip|Hint|Heading|Caption)$/;
const NEVER_TEXT = /^(className|.*ClassName|key|id|data-.*|d|href|to|src|type|role|name)$/;
const COMPARISONS = new Set(['===', '!==', '==', '!=', 'in', 'instanceof']);
const TRANSLATORS = new Set(['t', 'tx']);
const FUNCTIONS = new Set(['ArrowFunctionExpression', 'FunctionDeclaration', 'FunctionExpression']);

const textOf = (node) =>
	node.type === 'Literal'
		? typeof node.value === 'string'
			? node.value
			: null
		: node.quasis.map((quasi) => quasi.value.cooked ?? '').join(' ');

const nameOf = (node) => {
	if (node == null) return null;
	if (node.type === 'Identifier' || node.type === 'JSXIdentifier') return node.name;
	if (node.type === 'JSXNamespacedName') return `${node.namespace.name}:${node.name.name}`;
	if (node.type === 'Literal' && typeof node.value === 'string') return node.value;
	return null;
};

const isTextName = (name) => name != null && (TEXT_NAMES.has(name) || TEXT_SUFFIX.test(name));

/** The node a string's value flows into, past conditionals, `&&`/`||`/`??`, `+` and casts. */
const destination = (node) => {
	let child = node;
	let parent = node.parent;
	while (parent != null) {
		const passes =
			(parent.type === 'ConditionalExpression' && parent.test !== child) ||
			parent.type === 'LogicalExpression' ||
			(parent.type === 'BinaryExpression' && parent.operator === '+') ||
			parent.type === 'TSAsExpression' ||
			parent.type === 'TSSatisfiesExpression' ||
			parent.type === 'TSNonNullExpression';
		if (!passes) break;
		child = parent;
		parent = parent.parent;
	}
	return { child, parent };
};

const calleeName = (callee) => {
	if (callee.type === 'Identifier') return callee.name;
	if (callee.type === 'MemberExpression' && callee.object.type === 'Identifier') {
		return `${callee.object.name}.${nameOf(callee.property) ?? ''}`;
	}
	return null;
};

const atModuleLoad = (node) => {
	for (let up = node.parent; up != null; up = up.parent) {
		if (FUNCTIONS.has(up.type)) return false;
	}
	return true;
};

/** Whether a string with `text` that flows into `parent` (from `child`) is shown to a member. */
const shown = (text, child, parent) => {
	switch (parent?.type) {
		case 'JSXExpressionContainer':
			if (parent.parent.type === 'JSXAttribute') return attribute(text, parent.parent);
			return true;
		case 'JSXAttribute':
			return attribute(text, parent);
		case 'Property':
			if (parent.key === child) return false;
			if (isTextName(nameOf(parent.key)) && !parent.computed) return true;
			if (parent.computed) return CAPITALISED.test(text);
			return SENTENCE.test(text);
		case 'CallExpression': {
			const callee = calleeName(parent.callee);
			if (callee === 'notify.success' || callee === 'notify.error') return true;
			if (callee == null) return SENTENCE.test(text);
			if (TRANSLATORS.has(callee) || callee === 'require' || callee.startsWith('console.')) {
				return false;
			}
			return SENTENCE.test(text);
		}
		case 'NewExpression':
		case 'ThrowStatement':
		case 'ImportDeclaration':
		case 'ExportNamedDeclaration':
		case 'ExportAllDeclaration':
		case 'ImportExpression':
		case 'TSLiteralType':
		case 'TSEnumMember':
		case 'SwitchCase':
		case 'MemberExpression':
			return false;
		case 'BinaryExpression':
			return !COMPARISONS.has(parent.operator) && SENTENCE.test(text);
		default:
			return SENTENCE.test(text);
	}
};

const attribute = (text, node) => {
	const name = nameOf(node.name);
	if (isTextName(name)) return true;
	return !NEVER_TEXT.test(name ?? '') && SENTENCE.test(text);
};

/** @type {import('eslint').Rule.RuleModule} */
export const noLiteralUiText = {
	meta: {
		type: 'problem',
		docs: { description: 'Text a member sees comes from the catalog, through t()' },
		messages: {
			literal:
				'"{{text}}" is shown to members: add it to lib/i18n/en/<namespace>.json and render it with t().',
			moduleLoad:
				'{{name}}() at module load runs before the catalog is read: call it while rendering or acting.',
		},
		schema: [],
	},
	create(context) {
		const check = (node) => {
			const text = textOf(node);
			if (text == null || !LETTER.test(text) || KEY.test(text)) return;
			const { child, parent } = destination(node);
			if (shown(text, child, parent)) {
				context.report({
					node,
					messageId: 'literal',
					data: { text: text.trim().slice(0, 40) },
				});
			}
		};
		return {
			JSXText(node) {
				if (LETTER.test(node.value)) {
					context.report({
						node,
						messageId: 'literal',
						data: { text: node.value.trim().slice(0, 40) },
					});
				}
			},
			Literal: check,
			TemplateLiteral(node) {
				if (node.parent.type !== 'TaggedTemplateExpression') check(node);
			},
			CallExpression(node) {
				if (
					node.callee.type === 'Identifier' &&
					TRANSLATORS.has(node.callee.name) &&
					atModuleLoad(node)
				) {
					context.report({
						node,
						messageId: 'moduleLoad',
						data: { name: node.callee.name },
					});
				}
			},
		};
	},
};

export default { rules: { 'no-literal-ui-text': noLiteralUiText } };
