import { api, ApiError } from "../api";

/** Puts a free-library book on the reader's shelf and answers with its id there. */
export async function addToShelf(classic: string): Promise<string> {
  try {
    return (await api.addClassic(classic)).book_id;
  } catch (problem) {
    // Hosted mode: it is on the shelf already (added from elsewhere meanwhile), which is what was asked.
    if (problem instanceof ApiError && problem.code === "already_on_shelf") {
      const shelved = await api.classic(classic).catch(() => null);
      if (shelved?.book_id) return shelved.book_id;
    }
    throw problem;
  }
}
