// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

/** Tables of a Hopsworks data source, mounted as feature groups. */
export type DataSourceSelection = {
	data_source: string;
	tables: 'all' | string[];
	/** Null when the data source names a single database. */
	database: string | null;
	exclude?: string[];
};

export type FeatureGroupRef = {
	name: string;
	version: number;
};

/** Feature groups picked directly. */
export type FeatureGroupSelection = {
	feature_groups: 'all' | FeatureGroupRef[];
	exclude?: string[];
	/**
	 * The data source entry over the project's online database whose
	 * `tables: all` stands for this entry, when `ontology.yaml` has no
	 * `feature_groups` entry of its own.
	 */
	implied_by?: string;
};

export type SourceSelection = DataSourceSelection | FeatureGroupSelection;

/** What the catalog holds of a source, against what `ontology.yaml` names. */
export type SourceState =
	/** The catalog holds what `ontology.yaml` names. */
	| 'ingested'
	/** Named in `ontology.yaml`, not ingested yet. */
	| 'added'
	/** Its entry was changed since it was ingested. */
	| 'changed'
	/** No longer named in `ontology.yaml`: the next ingest removes it. */
	| 'removed';

/** One source of the system: a schema of the catalog, or one `ontology.yaml` names that is not ingested yet. */
export type Source = {
	schema: string;
	/** The feature store it is filed under; null until it is ingested. */
	database_name: string | null;
	/** Tables the catalog holds of it. */
	tables: number;
	/** The entry the catalog was ingested from; for a source not ingested yet, the entry `ontology.yaml` has. */
	source: SourceSelection;
	/** The entry `ontology.yaml` has now; null when it names the source no longer, or another entry stands for it. */
	configured: SourceSelection | null;
	state: SourceState;
};

/** What a change of the sources writes: `database` and `exclude` only where they say something. */
export type SourceEntry =
	| { data_source: string; database?: string; tables: 'all' | string[]; exclude?: string[] }
	| { feature_groups: 'all' | FeatureGroupRef[]; exclude?: string[] };

/** What became of starting the ingest job, which takes the sources in. */
export type IngestJob = {
	/** Whether the request started a run. */
	started: boolean;
	/** Whether a run is queued or under way: the one started, or an earlier one that read the sources before the request. */
	running: boolean;
	/** Why no run could be started. */
	error: string | null;
};

export type SourcesWritten = {
	sources: SourceEntry[];
	ingest: IngestJob;
};

/** A table a data source lists, as a list of tables names it. */
export type AvailableTable = {
	name: string;
	schema: string | null;
	/** Whether the data source's entry in `ontology.yaml` selects it. */
	selected: boolean;
};

export type AvailableTables = {
	data_source: string;
	databases: string[];
	/** The database whose tables are listed; null where one has to be chosen. */
	database: string | null;
	tables: AvailableTable[];
	/** Tables the data source's entry names that are not among `tables`; an entry made of `tables` leaves them out. */
	unlisted: string[];
};

export type AvailableFeatureGroup = FeatureGroupRef & {
	kind: string;
	/** Whether the `feature_groups` entry of `ontology.yaml` selects it. */
	selected: boolean;
};
