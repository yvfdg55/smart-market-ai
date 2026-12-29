import { ApiError } from "./api";
import { authedFetch } from "./session";

/** Fetch as an administrator; returns null when MFA has not been enabled yet. */
export async function adminFetch<T>(path: string): Promise<T | null> {
  try {
    return await authedFetch<T>(path);
  } catch (error) {
    if (error instanceof ApiError && error.code === "mfa_required") return null;
    throw error;
  }
}
