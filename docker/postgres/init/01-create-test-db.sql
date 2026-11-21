-- Runs once, on first initialisation of the data volume.
-- Separate database for the test suite so tests never touch development data.
CREATE DATABASE eaos_test OWNER eaos;
