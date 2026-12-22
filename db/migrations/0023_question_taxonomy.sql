CREATE TABLE taxonomy_node (
    node_id TEXT PRIMARY KEY,
    parent_id TEXT REFERENCES taxonomy_node(node_id),
    kind TEXT NOT NULL CHECK(kind IN ('module','knowledge','pattern','method')),
    name TEXT NOT NULL CHECK(length(trim(name)) > 0),
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    UNIQUE(parent_id, kind, name)
);
CREATE UNIQUE INDEX taxonomy_module_name ON taxonomy_node(name) WHERE parent_id IS NULL;
CREATE TABLE taxonomy_method (
    method_id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE taxonomy_method_placement (
    node_id TEXT PRIMARY KEY REFERENCES taxonomy_node(node_id),
    method_id TEXT NOT NULL REFERENCES taxonomy_method(method_id),
    advanced INTEGER NOT NULL CHECK(advanced IN (0,1))
);
CREATE TABLE taxonomy_classification (
    question_id TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    node_id TEXT NOT NULL REFERENCES taxonomy_node(node_id),
    part TEXT NOT NULL DEFAULT '',
    evidence TEXT NOT NULL,
    PRIMARY KEY(question_id,node_id,part)
);

CREATE INDEX taxonomy_classification_node ON taxonomy_classification(node_id, question_id);
CREATE INDEX taxonomy_placement_method ON taxonomy_method_placement(method_id);
CREATE INDEX taxonomy_node_parent ON taxonomy_node(parent_id, sort_order);

CREATE TABLE taxonomy_reviewed_solution (
    question_id TEXT PRIMARY KEY REFERENCES question(question_id) ON DELETE CASCADE,
    position INTEGER NOT NULL UNIQUE
);
