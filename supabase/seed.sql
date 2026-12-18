-- Seed the store reference table used by profiles.store_id. Matches data/demo/stores.csv.
insert into public.stores (store_id, name) values
  ('S01', 'Banjara Hills'),
  ('S02', 'Gachibowli'),
  ('S03', 'Kukatpally'),
  ('S04', 'Secunderabad'),
  ('S05', 'Madhapur'),
  ('S06', 'Dilsukhnagar'),
  ('S07', 'Uppal'),
  ('S08', 'Begumpet')
on conflict (store_id) do nothing;

-- After creating your users in Supabase Auth (Dashboard or SQL editor), give them
-- their application role and store. Only run statements like these while signed in
-- as the service role / postgres user, never with an anon or user session:
--   update public.profiles set role = 'admin' where email = 'admin@example.com';
--   update public.profiles set role = 'manager', store_id = 'S01' where email = 'manager@example.com';
--   update public.profiles set role = 'staff',   store_id = 'S01' where email = 'staff@example.com';
