-- =====================================================================
-- DEMO / DEVELOPMENT SEED — never load in production.
-- Station operator for LUS-0001 (Zambezi Cairo Road), password ChangeMe123! like the
-- other demo users. Needs migration 006_station_operator.sql.
-- =====================================================================
SET search_path = fms, public;

INSERT INTO users (email, full_name, password_hash, role, company_id, province_id) VALUES
  ('attendant@zambezi.local', 'Cairo Road Shift Supervisor',
   'scrypt$16384$8$1$w7vXiGeMVRNXTVyw+ec+QA==$vroHQeQLZHrHADYdk9MAwvlI7W9dX1d00faizG29Pajs3P+cr0UxH21raUzaW694nYo+s7oy7PM3G+7ByUg2Iw==',
   'operator', '11111111-1111-1111-1111-111111111111', NULL)
ON CONFLICT (email) DO NOTHING;

INSERT INTO user_station_access (user_id, station_id)
SELECT u.id, 'aaaaaaaa-0000-0000-0000-000000000001' FROM users u WHERE u.email = 'attendant@zambezi.local'
ON CONFLICT DO NOTHING;
