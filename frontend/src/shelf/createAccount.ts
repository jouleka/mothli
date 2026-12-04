import { ApiError, api } from "../api";

/** "Create a new account", then the shelf. A ticket whose way belongs to an account by now
 * (`409 identity_known`, ADR 0054), or that has run out (`404`), makes nothing: the person signs in
 * again. */
export async function createThenEnter(): Promise<void> {
  try {
    await api.createAccount();
  } catch (error) {
    if (error instanceof ApiError && (error.code === "identity_known" || error.status === 404)) {
      window.location.assign("/?signin=again");
      return;
    }
    throw error;
  }
  window.location.assign("/");
}
