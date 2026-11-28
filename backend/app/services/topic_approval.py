import json
import logging
import re
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.database.connection import Database, db
from app.models.schemas import (
    BatchTopicApprovalRequest,
    BatchTopicApprovalResponse,
    TopicProvenanceItem,
    SubtopicProvenanceItem,
    TopicProvenanceResponse
)

logger = logging.getLogger("practicego.topic_approval")

def normalize_title(title: str) -> str:
    """Normalizes topic title by stripping numbering prefixes and lowercasing."""
    cleaned = title.strip().lower()
    cleaned = re.sub(r"^(?:(?:unit|chapter|section|module|part)\s*(?:[0-9]+|[ivxlcdm]+)?|[0-9]+[\.\d]*)\s*[:\.\-–—]?\s*", "", cleaned)
    return cleaned.strip()

class TopicApprovalService:
    """
    Topic Approval & Atomic Persistence Engine (Phase 3 Stage 3.4).
    Guarantees:
    - Atomicity: all writes (topics, subtopics, document_topic_links, document_subtopic_links,
      topic_prerequisites) commit in a single transaction or roll back completely on failure.
    - Academic Data Protection: never modifies/deletes attempts, never silently merges topics
      with active attempts or questions, never alters learning statuses automatically.
    - Grounded Provenance: preserves first-valid citations with canonical COALESCE.
    - Subject Isolation: strictly filters and validates operations within the target subject.
    """

    def __init__(self, database: Database = db):
        self.db = database

    def enrich_staged_topics_with_duplicates(
        self,
        subject_id: str,
        topics: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """
        Scans existing topics for the subject and annotates each staged topic with duplicate
        detection metadata so students can review potential collisions prior to approval.
        """
        conn = self.db.get_connection()
        cursor = conn.execute(
            """
            SELECT t.id, t.title, t.unit_title, t.chapter_title,
                   (SELECT COUNT(*) FROM questions q WHERE q.topic_id = t.id) as question_count,
                   (SELECT COUNT(*) FROM attempts a JOIN questions q ON a.question_id = q.id WHERE q.topic_id = t.id) as attempt_count
            FROM topics t
            WHERE t.subject_id = ?;
            """,
            (subject_id,)
        )
        existing_topics = [dict(r) for r in cursor.fetchall()]

        # Build O(1) lookup tables to eliminate N*M quadratic scan
        exact_map: dict[str, dict[str, Any]] = {}
        norm_map: dict[str, dict[str, Any]] = {}
        for ext in existing_topics:
            raw = ext["title"].strip().lower()
            if raw not in exact_map:
                exact_map[raw] = ext
            n = normalize_title(ext["title"])
            if len(n) > 3 and n not in norm_map:
                norm_map[n] = ext

        for top in topics:
            raw_title = (top.get("title") or "").strip()
            norm_title = normalize_title(raw_title)

            # O(1) exact title match first
            matched: dict[str, Any] | None = exact_map.get(raw_title.lower())
            # O(1) normalized title match fallback
            if not matched and len(norm_title) > 3:
                matched = norm_map.get(norm_title)

            if matched:
                has_history = matched["attempt_count"] > 0 or matched["question_count"] > 0
                top["matched_topic_id"] = matched["id"]
                top["matched_topic_title"] = matched["title"]
                top["is_potential_duplicate"] = True
                top["has_existing_attempts"] = has_history
                if has_history:
                    top["duplicate_reason"] = (
                        f"Matches existing topic '{matched['title']}' (id: {matched['id']}) "
                        f"which has active practice history ({matched['attempt_count']} attempts, "
                        f"{matched['question_count']} questions). Will not be merged automatically."
                    )
                else:
                    top["duplicate_reason"] = (
                        f"Matches existing topic '{matched['title']}' (id: {matched['id']}) in this subject."
                    )
            else:
                top["matched_topic_id"] = None
                top["matched_topic_title"] = None
                top["is_potential_duplicate"] = False
                top["has_existing_attempts"] = False
                top["duplicate_reason"] = None

        return topics

    def batch_approve(
        self,
        request: BatchTopicApprovalRequest
    ) -> BatchTopicApprovalResponse:
        """
        Atomically persists an approved batch of topics, subtopics, and provenance links.
        Guarantees 100% rollback on any database or constraint error.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        conn = self.db.get_connection()

        # 0. Validate Batch Content independently at Service Layer
        if not request.topics or len(request.topics) == 0:
            raise ValueError("Approval batch must contain at least one topic.")

        # 1. Validate Subject exists
        subj_row = conn.execute("SELECT id FROM subjects WHERE id = ?;", (request.subject_id,)).fetchone()
        if not subj_row:
            raise ValueError(f"Subject '{request.subject_id}' does not exist.")

        # 2. Validate Document exists and belongs to subject
        doc_row = conn.execute(
            "SELECT id, subject_id, filename FROM documents WHERE id = ?;",
            (request.document_id,)
        )
        doc = doc_row.fetchone()
        if not doc:
            raise ValueError(f"Document '{request.document_id}' does not exist.")
        if doc["subject_id"] != request.subject_id:
            raise ValueError(
                f"Document '{request.document_id}' belongs to subject '{doc['subject_id']}', "
                f"not '{request.subject_id}'."
            )

        # Query existing topics in subject to protect active history
        cur_existing = conn.execute(
            """
            SELECT t.id, t.title, t.unit_title, t.chapter_title, t.learning_status, t.sort_order,
                   (SELECT COUNT(*) FROM questions q WHERE q.topic_id = t.id) as question_count,
                   (SELECT COUNT(*) FROM attempts a JOIN questions q ON a.question_id = q.id WHERE q.topic_id = t.id) as attempt_count,
                   EXISTS(SELECT 1 FROM document_topic_links dtl WHERE dtl.topic_id = t.id AND dtl.document_id = ?) as linked_to_this_doc
            FROM topics t
            WHERE t.subject_id = ?;
            """,
            (request.document_id, request.subject_id)
        )
        existing_topics_map = {r["id"]: dict(r) for r in cur_existing.fetchall()}
        existing_by_title: dict[str, dict[str, Any]] = {
            r["title"].strip().lower(): r for r in existing_topics_map.values()
        }

        # Track statistics
        created_topics_count = 0
        updated_topics_count = 0
        created_subtopics_count = 0
        reused_subtopics_count = 0
        saved_topic_ids: list[str] = []
        warnings: list[str] = []
        temp_id_to_persisted_id: dict[str, str] = {}

        # 3. Begin atomic transaction
        with self.db.transaction() as tx_conn:
            # Query max sort_order
            max_order_row = tx_conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) FROM topics WHERE subject_id = ?;",
                (request.subject_id,)
            ).fetchone()
            current_max_sort_order = max_order_row[0] if max_order_row else 0

            # Pre-fetch document chunks to eliminate N+1 queries during link resolution
            chunk_rows = tx_conn.execute(
                "SELECT id, page_number FROM document_chunks WHERE document_id = ?;",
                (request.document_id,)
            ).fetchall()
            valid_chunk_ids = {r[0] for r in chunk_rows}
            chunk_id_by_page = {r[1]: r[0] for r in chunk_rows if r[1] is not None}

            # Pre-fetch existing subtopics for known topics to eliminate N+1 SELECT queries
            topic_ids_to_query = list(existing_topics_map.keys())
            existing_subtopics_map: dict[tuple[str, str], str] = {}
            if topic_ids_to_query:
                placeholders = ",".join("?" for _ in topic_ids_to_query)
                sub_rows = tx_conn.execute(
                    f"SELECT id, topic_id, LOWER(TRIM(title)) FROM subtopics WHERE topic_id IN ({placeholders});",
                    topic_ids_to_query
                ).fetchall()
                for s_id, t_id, s_title in sub_rows:
                    existing_subtopics_map[(t_id, s_title)] = s_id

            # In-memory tracking of all persisted topic IDs for prerequisite verification
            persisted_topic_ids = set(existing_topics_map.keys())

            for topic_req in request.topics:
                clean_title = topic_req.title.strip()
                if not clean_title:
                    continue

                target_topic_id: str | None = None
                is_new_topic = False

                # Case A: Explicit existing_topic_id provided by student
                if topic_req.existing_topic_id:
                    ext = existing_topics_map.get(topic_req.existing_topic_id)
                    if not ext:
                        raise ValueError(
                            f"Specified existing_topic_id '{topic_req.existing_topic_id}' "
                            f"does not exist in subject '{request.subject_id}'."
                        )
                    target_topic_id = topic_req.existing_topic_id
                    updated_topics_count += 1

                    # Non-destructively populate missing container fields
                    if topic_req.unit_title and not ext["unit_title"]:
                        tx_conn.execute(
                            "UPDATE topics SET unit_title = ? WHERE id = ?;",
                            (topic_req.unit_title, target_topic_id)
                        )
                    if topic_req.chapter_title and not ext["chapter_title"]:
                        tx_conn.execute(
                            "UPDATE topics SET chapter_title = ? WHERE id = ?;",
                            (topic_req.chapter_title, target_topic_id)
                        )
                    if topic_req.description and not ext.get("description"):
                        tx_conn.execute(
                            "UPDATE topics SET description = ? WHERE id = ?;",
                            (topic_req.description, target_topic_id)
                        )

                # Case B: Match existing topic by title in this subject
                elif clean_title.lower() in existing_by_title:
                    matched_ext = existing_by_title[clean_title.lower()]
                    has_academic_history = (
                        matched_ext["attempt_count"] > 0
                        or matched_ext["question_count"] > 0
                        or matched_ext["id"].startswith("top-")
                    )

                    # CRITICAL REQUIREMENT: Never silently merge existing seeded topics or topics with questions/attempts
                    if has_academic_history:
                        # Create distinct topic to protect academic history
                        target_topic_id = f"top_{request.subject_id}_{uuid4().hex[:12]}"
                        is_new_topic = True
                        warnings.append(
                            f"Topic '{clean_title}' matches existing topic '{matched_ext['title']}' "
                            f"(id: {matched_ext['id']}) with active questions/attempts; "
                            f"created as distinct topic '{target_topic_id}' to protect student history."
                        )
                    elif matched_ext["linked_to_this_doc"]:
                        # Repeated approval of the same document: reuse existing topic safely
                        target_topic_id = matched_ext["id"]
                        updated_topics_count += 1
                    else:
                        # Unseeded topic without questions/attempts: safe to reuse
                        target_topic_id = matched_ext["id"]
                        updated_topics_count += 1

                # Case C: Completely new topic
                else:
                    target_topic_id = f"top_{request.subject_id}_{uuid4().hex[:12]}"
                    is_new_topic = True

                # Insert topic if new
                if is_new_topic:
                    current_max_sort_order += 1
                    sort_order = topic_req.sort_order if topic_req.sort_order > 0 else current_max_sort_order
                    tx_conn.execute(
                        """
                        INSERT INTO topics (
                            id, subject_id, unit_title, chapter_title, title,
                            description, learning_status, sort_order, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            target_topic_id,
                            request.subject_id,
                            topic_req.unit_title,
                            topic_req.chapter_title,
                            clean_title,
                            topic_req.description,
                            "not_started",
                            sort_order,
                            now_iso
                        )
                    )
                    created_topics_count += 1

                saved_topic_ids.append(target_topic_id)
                persisted_topic_ids.add(target_topic_id)
                existing_by_title[clean_title.lower()] = {
                    "id": target_topic_id,
                    "title": clean_title,
                    "attempt_count": 0,
                    "question_count": 0,
                    "linked_to_this_doc": True
                }
                if topic_req.temp_id:
                    temp_id_to_persisted_id[topic_req.temp_id] = target_topic_id
                temp_id_to_persisted_id[clean_title.lower()] = target_topic_id

                # 4. Save Topic Provenance in document_topic_links with canonical COALESCE
                source_pages_json = json.dumps(topic_req.source_pages) if topic_req.source_pages else None
                source_chunk_ids_json = json.dumps(topic_req.source_chunk_ids) if topic_req.source_chunk_ids else None
                tx_conn.execute(
                    """
                    INSERT INTO document_topic_links (
                        document_id, topic_id, relevance_score,
                        source_pages, source_chunk_ids, source_snippet,
                        unit_source_page, unit_source_chunk_id, unit_source_snippet,
                        chapter_source_page, chapter_source_chunk_id, chapter_source_snippet
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(document_id, topic_id) DO UPDATE SET
                        relevance_score = excluded.relevance_score,
                        source_pages = COALESCE(document_topic_links.source_pages, excluded.source_pages),
                        source_chunk_ids = COALESCE(document_topic_links.source_chunk_ids, excluded.source_chunk_ids),
                        source_snippet = COALESCE(document_topic_links.source_snippet, excluded.source_snippet),
                        unit_source_page = COALESCE(document_topic_links.unit_source_page, excluded.unit_source_page),
                        unit_source_chunk_id = COALESCE(document_topic_links.unit_source_chunk_id, excluded.unit_source_chunk_id),
                        unit_source_snippet = COALESCE(document_topic_links.unit_source_snippet, excluded.unit_source_snippet),
                        chapter_source_page = COALESCE(document_topic_links.chapter_source_page, excluded.chapter_source_page),
                        chapter_source_chunk_id = COALESCE(document_topic_links.chapter_source_chunk_id, excluded.chapter_source_chunk_id),
                        chapter_source_snippet = COALESCE(document_topic_links.chapter_source_snippet, excluded.chapter_source_snippet);
                    """,
                    (
                        request.document_id,
                        target_topic_id,
                        topic_req.confidence_score,
                        source_pages_json,
                        source_chunk_ids_json,
                        topic_req.source_snippet,
                        topic_req.unit_source_page,
                        topic_req.unit_source_chunk_id,
                        topic_req.unit_source_snippet,
                        topic_req.chapter_source_page,
                        topic_req.chapter_source_chunk_id,
                        topic_req.chapter_source_snippet
                    )
                )

                # 5. Save Subtopics & Provenance (Using O(1) in-memory maps)
                sub_order = 0
                for sub in topic_req.subtopics:
                    sub_clean = sub.title.strip()
                    if not sub_clean:
                        continue
                    sub_order += 1

                    sub_key = (target_topic_id, sub_clean.lower())
                    if sub_key in existing_subtopics_map:
                        sub_id = existing_subtopics_map[sub_key]
                        reused_subtopics_count += 1
                    else:
                        sub_id = f"sub_{uuid4().hex[:12]}"
                        tx_conn.execute(
                            """
                            INSERT INTO subtopics (
                                id, topic_id, title, learning_status, sort_order, created_at
                            ) VALUES (?, ?, ?, 'not_started', ?, ?);
                            """,
                            (sub_id, target_topic_id, sub_clean, sub_order, now_iso)
                        )
                        existing_subtopics_map[sub_key] = sub_id
                        created_subtopics_count += 1

                    # Resolve foreign key reference for source_chunk_id -> document_chunks(id)
                    effective_chunk_id: str | None = None
                    if sub.source_chunk_id and sub.source_chunk_id in valid_chunk_ids:
                        effective_chunk_id = sub.source_chunk_id
                    elif sub.source_page is not None and sub.source_page in chunk_id_by_page:
                        effective_chunk_id = chunk_id_by_page[sub.source_page]

                    # Subtopic provenance link with canonical COALESCE
                    tx_conn.execute(
                        """
                        INSERT INTO document_subtopic_links (
                            document_id, subtopic_id, source_page, source_chunk_id,
                            raw_text, relevance_score, created_at
                        ) VALUES (?, ?, ?, ?, ?, 1.0, ?)
                        ON CONFLICT(document_id, subtopic_id) DO UPDATE SET
                            source_page = COALESCE(document_subtopic_links.source_page, excluded.source_page),
                            source_chunk_id = COALESCE(document_subtopic_links.source_chunk_id, excluded.source_chunk_id),
                            raw_text = COALESCE(document_subtopic_links.raw_text, excluded.raw_text);
                        """,
                        (
                            request.document_id,
                            sub_id,
                            sub.source_page,
                            effective_chunk_id,
                            sub.raw_text,
                            now_iso
                        )
                    )

            # 6. Save Grounded Prerequisites (Zero extra SELECT queries)
            for topic_req in request.topics:
                if not topic_req.explicit_prerequisites:
                    continue
                topic_id = temp_id_to_persisted_id.get(topic_req.temp_id or topic_req.title.strip().lower())
                if not topic_id:
                    continue

                for prereq_title in topic_req.explicit_prerequisites:
                    clean_prereq = prereq_title.strip()
                    prereq_id = temp_id_to_persisted_id.get(clean_prereq.lower())
                    if not prereq_id:
                        ext_match = existing_by_title.get(clean_prereq.lower())
                        if ext_match:
                            prereq_id = ext_match["id"]

                    if prereq_id and prereq_id != topic_id:
                        if prereq_id in persisted_topic_ids:
                            tx_conn.execute(
                                "INSERT OR IGNORE INTO topic_prerequisites (topic_id, prerequisite_topic_id) VALUES (?, ?);",
                                (topic_id, prereq_id)
                            )
                        else:
                            logger.warning(
                                "Skipping prerequisite '%s' (id: %s) for topic '%s': prerequisite not persisted in database.",
                                clean_prereq, prereq_id, topic_id
                            )

        approved_count = len(saved_topic_ids)
        rejected_count = len(request.rejected_temp_ids)

        logger.info(
            "AUDIT: Topic batch approval completed: document_id=%s, subject_id=%s, approved=%d "
            "(created=%d, updated=%d), subtopics=%d (created=%d, reused=%d), rejected=%d",
            request.document_id,
            request.subject_id,
            approved_count,
            created_topics_count,
            updated_topics_count,
            created_subtopics_count + reused_subtopics_count,
            created_subtopics_count,
            reused_subtopics_count,
            rejected_count
        )

        return BatchTopicApprovalResponse(
            success=True,
            document_id=request.document_id,
            subject_id=request.subject_id,
            approved_topics_count=approved_count,
            created_topics_count=created_topics_count,
            updated_topics_count=updated_topics_count,
            created_subtopics_count=created_subtopics_count,
            reused_subtopics_count=reused_subtopics_count,
            rejected_topics_count=rejected_count,
            saved_topic_ids=saved_topic_ids,
            potential_duplicate_warnings=warnings,
            approved_at=now_iso
        )

    def get_topic_provenance(self, topic_id: str) -> TopicProvenanceResponse | None:
        """
        Retrieves detailed four-level provenance across all documents referencing this topic.
        """
        conn = self.db.get_connection()
        top_row = conn.execute(
            "SELECT id, title, unit_title, chapter_title FROM topics WHERE id = ?;",
            (topic_id,)
        ).fetchone()
        if not top_row:
            return None

        # Fetch document links
        doc_rows = conn.execute(
            """
            SELECT dtl.*, d.filename as document_filename
            FROM document_topic_links dtl
            JOIN documents d ON dtl.document_id = d.id
            WHERE dtl.topic_id = ?;
            """,
            (topic_id,)
        ).fetchall()

        doc_items: list[TopicProvenanceItem] = []
        for r in doc_rows:
            # Parse source pages
            pages: list[int] = []
            if r["source_pages"]:
                try:
                    pages = json.loads(r["source_pages"])
                except Exception:
                    pages = []

            # Parse chunk ids
            chunk_ids: list[str] = []
            if r["source_chunk_ids"]:
                try:
                    chunk_ids = json.loads(r["source_chunk_ids"])
                except Exception:
                    chunk_ids = []

            doc_items.append(
                TopicProvenanceItem(
                    document_id=r["document_id"],
                    document_filename=r["document_filename"],
                    relevance_score=r["relevance_score"] or 1.0,
                    source_pages=pages,
                    source_chunk_ids=chunk_ids,
                    source_snippet=r["source_snippet"],
                    unit_source_page=r["unit_source_page"],
                    unit_source_chunk_id=r["unit_source_chunk_id"],
                    unit_source_snippet=r["unit_source_snippet"],
                    chapter_source_page=r["chapter_source_page"],
                    chapter_source_chunk_id=r["chapter_source_chunk_id"],
                    chapter_source_snippet=r["chapter_source_snippet"]
                )
            )

        # Fetch subtopic links
        sub_rows = conn.execute(
            """
            SELECT s.id as subtopic_id, s.title as subtopic_title,
                   dsl.document_id, d.filename as document_filename,
                   dsl.source_page, dsl.source_chunk_id, dsl.raw_text
            FROM subtopics s
            LEFT JOIN document_subtopic_links dsl ON s.id = dsl.subtopic_id
            LEFT JOIN documents d ON dsl.document_id = d.id
            WHERE s.topic_id = ?
            ORDER BY s.sort_order ASC, dsl.created_at ASC, dsl.document_id ASC;
            """,
            (topic_id,)
        ).fetchall()

        sub_items: list[SubtopicProvenanceItem] = []
        for sr in sub_rows:
            if sr["document_id"]:
                sub_items.append(
                    SubtopicProvenanceItem(
                        subtopic_id=sr["subtopic_id"],
                        subtopic_title=sr["subtopic_title"],
                        document_id=sr["document_id"],
                        document_filename=sr["document_filename"],
                        source_page=sr["source_page"],
                        source_chunk_id=sr["source_chunk_id"],
                        raw_text=sr["raw_text"]
                    )
                )

        return TopicProvenanceResponse(
            topic_id=top_row["id"],
            topic_title=top_row["title"],
            unit_title=top_row["unit_title"],
            chapter_title=top_row["chapter_title"],
            documents=doc_items,
            subtopics=sub_items
        )

# Singleton service instance
topic_approval_service = TopicApprovalService()

