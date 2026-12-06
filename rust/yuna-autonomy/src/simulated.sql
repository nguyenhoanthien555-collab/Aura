CREATE TABLE simulated_routine_days (
    day INTEGER PRIMARY KEY CHECK (day BETWEEN 1 AND 3652059),
    phase INTEGER NOT NULL CHECK (phase BETWEEN 0 AND 3),
    goal_step INTEGER NOT NULL CHECK (goal_step BETWEEN 0 AND 3)
);

CREATE TABLE simulated_personal_goal (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    steps INTEGER NOT NULL CHECK (steps BETWEEN 0 AND 3)
);

INSERT INTO simulated_personal_goal VALUES (1, 0);
PRAGMA application_id = 0x59554e53;
PRAGMA user_version = 1;
