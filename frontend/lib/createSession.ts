// Create a session, join it as the creator, and remember both tokens.

import { api, type CreateSessionBody } from "./api";
import { rememberDisplayName, saveCreds } from "./storage";

/** Returns the new session id. The creator becomes the admin and a participant. */
export async function createAndJoin(
  body: CreateSessionBody,
  displayName: string,
  role: "trader" | "regulator" = "trader",
): Promise<string> {
  const name = displayName.trim().slice(0, 32) || "Player";
  const { session_id, admin_token } = await api.createSession(body);
  const joined = await api.join(session_id, name, role);
  rememberDisplayName(name);
  saveCreds(session_id, {
    adminToken: admin_token,
    token: joined.token,
    participantId: joined.participant_id,
    displayName: name,
    role,
  });
  return session_id;
}
