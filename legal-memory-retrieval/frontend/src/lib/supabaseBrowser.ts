import { createClient, type SupabaseClient } from "@supabase/supabase-js";

let client: SupabaseClient | null | undefined;

/** The browser client for the consent page. Null until both public settings are present.
 * The publishable key is safe in the browser. The secret key must never be passed here. */
export function browserSupabase(): SupabaseClient | null {
  if (client !== undefined) return client;
  const url = import.meta.env.VITE_SUPABASE_URL?.trim();
  const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY?.trim();
  client = url && key ? createClient(url, key) : null;
  return client;
}
