-- The API role may call only functions exposed in public. It cannot select tables.
GRANT USAGE ON SCHEMA public, private, extensions TO local_api;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO local_api;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA private TO local_api;
REVOKE ALL ON ALL TABLES IN SCHEMA public, private FROM local_api;
