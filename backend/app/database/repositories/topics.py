from datetime import datetime, timezone
from typing import Any
from app.database.connection import Database
from app.models.schemas import TopicCreate

class TopicsRepository:
    def __init__(self, db: Database):
        self.db = db

    def get_by_subject(self, subject_id: str) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        cursor = conn.execute(
            "SELECT * FROM topics WHERE subject_id = ? ORDER BY sort_order ASC;",
            (subject_id,)
        )
        topics = [dict(row) for row in cursor.fetchall()]

        for t in topics:
            # Subtopics with deterministic canonical provenance (1 citation per academic subtopic)
            sub_cur = conn.execute(
                """
                SELECT s.*, dsl.source_page, dsl.source_chunk_id, dsl.raw_text
                FROM subtopics s
                LEFT JOIN (
                    SELECT subtopic_id, source_page, source_chunk_id, raw_text,
                           ROW_NUMBER() OVER (
                               PARTITION BY subtopic_id
                               ORDER BY created_at ASC, document_id ASC
                           ) as rn
                    FROM document_subtopic_links
                ) dsl ON s.id = dsl.subtopic_id AND dsl.rn = 1
                WHERE s.topic_id = ?
                ORDER BY s.sort_order ASC;
                """,
                (t["id"],)
            )
            t["subtopics"] = [dict(r) for r in sub_cur.fetchall()]

            # Prerequisites
            pre_cur = conn.execute(
                "SELECT prerequisite_topic_id FROM topic_prerequisites WHERE topic_id = ?;",
                (t["id"],)
            )
            t["prerequisites"] = [r[0] for r in pre_cur.fetchall()]

            # Question completion counts
            q_cur = conn.execute("SELECT COUNT(*) FROM questions WHERE topic_id = ?;", (t["id"],))
            t["total_questions"] = q_cur.fetchone()[0]

            comp_cur = conn.execute(
                """
                SELECT COUNT(DISTINCT q.id) FROM questions q
                INNER JOIN attempts a ON q.id = a.question_id
                WHERE q.topic_id = ? AND a.is_correct = 1;
                """,
                (t["id"],)
            )
            t["completed_questions"] = comp_cur.fetchone()[0]

        return topics

    def get_by_id(self, topic_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM topics WHERE id = ?;", (topic_id,))
        row = cursor.fetchone()
        if not row:
            return None
        t = dict(row)
        sub_cur = conn.execute(
            """
            SELECT s.*, dsl.source_page, dsl.source_chunk_id, dsl.raw_text
            FROM subtopics s
            LEFT JOIN (
                SELECT subtopic_id, source_page, source_chunk_id, raw_text,
                       ROW_NUMBER() OVER (
                           PARTITION BY subtopic_id
                           ORDER BY created_at ASC, document_id ASC
                       ) as rn
                FROM document_subtopic_links
            ) dsl ON s.id = dsl.subtopic_id AND dsl.rn = 1
            WHERE s.topic_id = ?
            ORDER BY s.sort_order ASC;
            """,
            (t["id"],)
        )
        t["subtopics"] = [dict(r) for r in sub_cur.fetchall()]
        pre_cur = conn.execute("SELECT prerequisite_topic_id FROM topic_prerequisites WHERE topic_id = ?;", (t["id"],))
        t["prerequisites"] = [r[0] for r in pre_cur.fetchall()]
        return t

    def create(self, topic: TopicCreate) -> dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO topics (id, subject_id, unit_title, chapter_title, title, description, learning_status, sort_order, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (topic.id, topic.subject_id, topic.unit_title, topic.chapter_title, topic.title, topic.description, topic.learning_status, topic.sort_order, now_iso)
            )
        return self.get_by_id(topic.id) # type: ignore

    def update_status(self, topic_id: str, status: str) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE topics SET learning_status = ? WHERE id = ?;",
                (status, topic_id)
            )
        return self.get_by_id(topic_id)

