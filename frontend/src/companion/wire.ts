/** The shapes the companion's routes send and answer, moved here from `api.ts` (which re-exports
 * them unchanged) so the companion core and the mobile apps can use them without the web client. */

/** A server-held source on an assistant turn. No excerpt travels with conversation history.
 * Resolve the opaque id again whenever a reader asks to see the text. */
export type AnswerPassage = {
  id: string; book_id: string; book_title: string; atom: number; chapter_label: string;
  claim: string; kind: "direct" | "interpretation";
};
export type ConversationMessage = { role: "user" | "assistant"; content: string; as_of_chapter: number };
/** One message of the home conversation, which runs across all the reader's books. */
export type HomeTurn = { role: "user" | "assistant"; content: string; created_at?: string; passages?: AnswerPassage[] };
/** One message of the conversation inside a book that the server may show now. `atom` is the
 * chapter the reader was in when it was written. */
export type BookTurn = { role: "user" | "assistant"; content: string; atom: number; reaction?: boolean; created_at?: string; passages?: AnswerPassage[] };
export type ReadFrontier = { id: string; atom: number; offset: number; position_epoch: number; available_chapter: number };
export type AskClaim = { text: string; citation_ids: number[] };
export type AskCitation = {
  id: number; ordinal: number; chapter_key: string; href: string; title: string; excerpt: string; cfi?: string;
};
export type AskCost = {
  currency: "USD"; usd: string; input_tokens: number; output_tokens: number;
  pricing_known: boolean;
  calls: { provider: string; model: string; usd: string }[];
  payer: string;
};
/** Chapters the reader went past without reading them here; Mothli may offer to count them. */
export type ReadSkipped = { book_id: string; title: string; atoms: number[]; chapters: string };
/** A book from the free library, not on the shelf, that a sentence of Mothli's reply named. */
export type SuggestedBook = { classic_id: string; title: string; author: string };
export type AskAnswer = {
  as_of_chapter: number; insufficient_evidence: boolean; claims: AskClaim[];
  citations: AskCitation[]; passages?: AnswerPassage[];
  /** Of the volumes before this book in its series; the conversation joins them to `passages`. */
  earlier_passages?: AnswerPassage[]; cost: AskCost | null;
  /** Present only when the reply said Mothli was not with the reader for some chapters. */
  offers?: ReadSkipped[];
  /** Home conversation only: books the reply suggested that the reader can add to the shelf. */
  suggested?: SuggestedBook[];
  answer_type?: "recap" | "conversation";
  // "prose": the claims are the sentences of one spoken reply, shown as a single paragraph.
  style?: "prose";
  closing?: string;
  calculation?: string;
  message?: string;
  acknowledgment?: string | null;
  recap?: string | null;
  status?: "ready" | "preparing" | "preparation_failed" | "not_started" | "paratext_only" | "ahead";
  read_frontier?: ReadFrontier;
};
export type SelectionAction = "explain" | "define" | "translate";
export type SelectionAssistAnswer = {
  message?: string | null;
  action: SelectionAction; as_of_chapter: number; insufficient_evidence: boolean;
  acknowledgment?: string | null;
  text: string | null; citation: (AskCitation & { cfi: string }) | null; cost: AskCost;
};
