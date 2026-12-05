-- Registry and demo accounts. FAKE data only: the repo is public.
-- Sensors match frontend/src/data/mock.ts so the dashboard looks the same
-- when it switches from mock data to the API.

INSERT INTO zones (zone_id, code, name, kind, outline, subscriber_count) VALUES
  ('east-legon', 'EL', 'East Legon', 'Residential',
   '[[5.652,-0.178],[5.651,-0.15],[5.64,-0.143],[5.626,-0.148],[5.624,-0.17],[5.632,-0.181]]', 860),
  ('makola', 'MK', 'Makola Market', 'Market / commerce',
   '[[5.5565,-0.2135],[5.5568,-0.204],[5.5505,-0.201],[5.545,-0.2045],[5.5452,-0.2125]]', 1240);

INSERT INTO gateways (gateway_id, zone_id) VALUES
  ('GW-EL-01', 'east-legon'),
  ('GW-MK-01', 'makola');

INSERT INTO sensors (sensor_id, type, zone_id, place, lat, lng) VALUES
  ('DL-EL-01', 'drain', 'east-legon', 'Lagos Ave culvert', 5.6395, -0.1652),
  ('DL-EL-02', 'drain', 'east-legon', 'Boundary Rd drain', 5.6448, -0.1561),
  ('DL-EL-03', 'drain', 'east-legon', 'American House junction', 5.6331, -0.1702),
  ('DL-EL-04', 'drain', 'east-legon', 'Okpoi Gonno stream', 5.6302, -0.1528),
  ('BF-EL-01', 'bin', 'east-legon', 'A&C Mall bin bay', 5.6362, -0.1611),
  ('BF-EL-02', 'bin', 'east-legon', 'Lagos Ave shops', 5.6412, -0.1667),
  ('BF-EL-03', 'bin', 'east-legon', 'Mensah Wood St', 5.6467, -0.1702),
  ('BF-EL-04', 'bin', 'east-legon', 'Boundary Rd market', 5.6284, -0.1625),
  ('AQ-EL-01', 'air', 'east-legon', 'Lagos Ave', 5.6383, -0.1631),
  ('AQ-EL-02', 'air', 'east-legon', 'Boundary Rd', 5.6431, -0.1532),
  ('RG-EL-01', 'rain', 'east-legon', 'Lagos Ave rain gauge', 5.6390, -0.1640),
  ('DL-MK-01', 'drain', 'makola', 'Kojo Thompson Rd drain', 5.5528, -0.2098),
  ('DL-MK-02', 'drain', 'makola', 'Okaishie main drain', 5.5541, -0.2068),
  ('DL-MK-03', 'drain', 'makola', 'Kinbu Rd culvert', 5.5487, -0.2041),
  ('DL-MK-04', 'drain', 'makola', 'Odaw side channel', 5.5498, -0.2118),
  ('BF-MK-01', 'bin', 'makola', 'Market square north', 5.5533, -0.2081),
  ('BF-MK-02', 'bin', 'makola', 'Market square south', 5.5509, -0.2077),
  ('BF-MK-03', 'bin', 'makola', 'Okaishie lorry stop', 5.5552, -0.2056),
  ('BF-MK-04', 'bin', 'makola', 'Kinbu Rd stalls', 5.5476, -0.2058),
  ('BF-MK-05', 'bin', 'makola', 'Kojo Thompson Rd stalls', 5.5517, -0.2109),
  ('BF-MK-06', 'bin', 'makola', 'Fish and meat section', 5.5494, -0.2093),
  ('AQ-MK-01', 'air', 'makola', 'Market square', 5.5521, -0.2087),
  ('AQ-MK-02', 'air', 'makola', 'Kinbu Rd', 5.5481, -0.2049),
  ('RG-MK-01', 'rain', 'makola', 'Makola rain gauge', 5.5515, -0.2080);

INSERT INTO sensor_state (sensor_id) SELECT sensor_id FROM sensors;

-- Same accounts as frontend/src/stores/admin.ts. Role labels, not real names.
INSERT INTO users (user_id, name, email, role, zone_id, status) VALUES
  ('U-01', 'AMA Officer 1',     'ama1@example.org',       'ama',       NULL,         'active'),
  ('U-02', 'AMA Officer 2',     'ama2@example.org',       'ama',       NULL,         'active'),
  ('U-03', 'NADMO Officer 1',   'nadmo1@example.org',     'nadmo',     NULL,         'active'),
  ('U-04', 'NADMO Officer 2',   'nadmo2@example.org',     'nadmo',     NULL,         'invited'),
  ('U-05', 'Team Makola 1',     'collector5@example.org', 'collector', 'makola',     'active'),
  ('U-06', 'Team Makola 2',     'collector6@example.org', 'collector', 'makola',     'active'),
  ('U-07', 'Team East Legon 1', 'collector7@example.org', 'collector', 'east-legon', 'active'),
  ('U-08', 'Team East Legon 2', 'collector8@example.org', 'collector', 'east-legon', 'suspended'),
  ('U-09', 'System Admin',      'admin@example.org',      'admin',     NULL,         'active');
