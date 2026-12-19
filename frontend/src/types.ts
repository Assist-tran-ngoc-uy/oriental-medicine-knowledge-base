export type Status = "UPLOADED" | "QUEUED" | "PROCESSING" | "REVIEW_REQUIRED" | "COMPLETED" | "FAILED" | "CANCELLED" | "PAUSED";
export type ReviewStatus = "UNREVIEWED" | "RAW" | "VALIDATING" | "NEEDS_RETRY" | "NEEDS_REVIEW" | "NEEDS_SECOND_REVIEW" | "UNCERTAIN" | "VERIFIED" | "REJECTED" | "SUPERSEDED";

export interface Book {
  id: string; title: string; han_title: string | null; author: string | null;
  book_type: string; language: string; status: Status; created_at: string;
}
export interface Page {
  id: string; page_number: number; image_path: string | null; original_width: number | null;
  original_height: number | null; status: Status; review_status: ReviewStatus; version: number;
  issue_count: number; text_quality_score: number | null;
}
export interface OCRLine {
  id: string; line_index: number; raw_text: string; normalized_text: string;
  corrected_text: string | null; confidence: number; polygon: number[][];
  language: string; review_status: ReviewStatus; version: number; reading_order: number;
}
export interface Chunk {
  id: string; title: string | null; content: string; content_type: string; token_count: number;
  page_start: number; page_end: number; review_status: ReviewStatus; parent_id: string | null;
  index_status: "PENDING" | "PROCESSING" | "INDEXED" | "STALE" | "FAILED" | "DELETED";
  content_version: number;
}
export interface Job {
  id: string; book_id: string; job_type: string; status: Status; progress: number; safe_error: string | null; created_at: string;
  current_item: number; total_items: number; checkpoint: Record<string, unknown>;
}
export interface SearchHit {
  chunk_id: string; content: string; title: string | null; book_id: string;
  page_start: number; page_end: number; content_type: string; score: number; retrieval_method: string;
  review_status: ReviewStatus; warning: string | null;
}

export interface ReviewQueueItem {
  id: string; kind: string; book_id: string; page_id: string; page_number: number;
  line_id: string; line_index: number; text: string; confidence: number; polygon: number[][];
  issue_type: string; severity: string; priority: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  message: string; review_status: ReviewStatus;
}

