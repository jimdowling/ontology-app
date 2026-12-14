// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { t } from '@/lib/i18n';

/** The file a system's sources are set in, named as it is. */
export const CONFIG_FILE = 'ontology.yaml';

/** The catalog schema the feature groups taken as a source are filed under. */
export const FEATURE_GROUPS_SCHEMA = 'feature_groups';

/**
 * What tables leaving the catalog means for the semantic layer and for
 * Hopsworks: the same for a source removed and for tables taken out of one.
 */
export const RemovalConsequences = () => (
	<>
		<p>{t('settings.sources.consequences.semantic')}</p>
		<p>{t('settings.sources.consequences.hopsworks')}</p>
		<p>{t('settings.sources.consequences.again')}</p>
	</>
);
