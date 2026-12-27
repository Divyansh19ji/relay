CREATE TABLE event_directory(slug text PRIMARY KEY, schema_name text NOT NULL UNIQUE);
INSERT INTO event_directory VALUES('default','public');
