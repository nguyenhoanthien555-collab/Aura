CREATE VIRTUAL TABLE yuna_episode_search USING fts5(
    content,
    content='episodic_memories',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER yuna_episode_search_insert AFTER INSERT ON episodic_memories BEGIN
    INSERT INTO yuna_episode_search(rowid, content) VALUES (new.id, new.content);
END;

CREATE TRIGGER yuna_episode_search_delete AFTER DELETE ON episodic_memories BEGIN
    INSERT INTO yuna_episode_search(yuna_episode_search, rowid, content)
    VALUES ('delete', old.id, old.content);
END;

CREATE TRIGGER yuna_episode_search_update AFTER UPDATE ON episodic_memories
WHEN new.id IS NOT old.id OR new.content IS NOT old.content BEGIN
    INSERT INTO yuna_episode_search(yuna_episode_search, rowid, content)
    VALUES ('delete', old.id, old.content);
    INSERT INTO yuna_episode_search(rowid, content) VALUES (new.id, new.content);
END;

INSERT INTO yuna_episode_search(yuna_episode_search) VALUES ('rebuild');
INSERT INTO yuna_episode_search(yuna_episode_search, rank) VALUES ('integrity-check', 1);
