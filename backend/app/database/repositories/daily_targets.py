"""
Daily Targets & Practice Routine Repository (Phase 7 Enhanced).
Manages student daily targets, planned vs completed tasks, and routine history.
"""

import json
from datetime import datetime, timezone
from typing import Any, List, Optional
from uuid import uuid4
from app.database.connection import Database
from app.models.schemas import DailyTargetConfigRequest


class DailyTargetsRepository:
    def __init__(self, db: Database):
        self.db = db

    def _has_enhanced_columns(self, conn) -> bool:
        cur = conn.execute("PRAGMA table_info(daily_targets);")
        cols = {row[1] for row in cur.fetchall()}
        return "target_duration_minutes" in cols

    def get_or_create_for_date(self, target_date: str) -> dict[str, Any]:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM daily_targets WHERE target_date = ?;", (target_date,))
        row = cursor.fetchone()

        if not row:
            target_id = f"target-{target_date}"
            now_iso = datetime.now(timezone.utc).isoformat()
            default_subjects = json.dumps(["ips", "maths", "webdev"])

            with self.db.transaction() as tx_conn:
                if self._has_enhanced_columns(tx_conn):
                    tx_conn.execute(
                        """
                        INSERT INTO daily_targets (
                            id, target_date, target_count, completed_count,
                            target_duration_minutes, focus_subjects, notes, created_at
                        ) VALUES (?, ?, 20, 0, 60, ?, NULL, ?);
                        """,
                        (target_id, target_date, default_subjects, now_iso)
                    )
                else:
                    tx_conn.execute(
                        """
                        INSERT INTO daily_targets (id, target_date, target_count, completed_count, created_at)
                        VALUES (?, ?, 20, 0, ?);
                        """,
                        (target_id, target_date, now_iso)
                    )

                # Seed default routine tasks
                default_tasks = [
                    (f"dtask-{target_date}-1", target_id, "Solve 10 questions in IPS & Maths", 0, 1),
                    (f"dtask-{target_date}-2", target_id, "Review mistakes & weak topics", 0, 2),
                    (f"dtask-{target_date}-3", target_id, "Complete 1 focused study session", 0, 3),
                ]
                tx_conn.executemany(
                    "INSERT INTO daily_target_tasks (id, daily_target_id, title, is_completed, sort_order) VALUES (?, ?, ?, ?, ?);",
                    default_tasks
                )
            row = conn.execute("SELECT * FROM daily_targets WHERE target_date = ?;", (target_date,)).fetchone()

        target = dict(row)
        # Parse focus_subjects
        if "focus_subjects" in target and target["focus_subjects"]:
            try:
                target["focus_subjects"] = json.loads(target["focus_subjects"])
            except Exception:
                target["focus_subjects"] = ["ips", "maths", "webdev"]
        else:
            target["focus_subjects"] = ["ips", "maths", "webdev"]

        if "target_duration_minutes" not in target or target["target_duration_minutes"] is None:
            target["target_duration_minutes"] = 60

        # Fetch tasks
        t_cursor = conn.execute(
            "SELECT * FROM daily_target_tasks WHERE daily_target_id = ? ORDER BY sort_order ASC;",
            (target["id"],)
        )
        target["tasks"] = [
            {
                "id": r["id"],
                "title": r["title"],
                "subject_id": r["subject_id"] if "subject_id" in r.keys() else None,
                "topic_id": r["topic_id"] if "topic_id" in r.keys() else None,
                "activity_type": r["activity_type"] if "activity_type" in r.keys() else "practice",
                "target_count": r["target_count"] if "target_count" in r.keys() else 1,
                "completed_count": r["completed_count"] if "completed_count" in r.keys() else 0,
                "is_completed": bool(r["is_completed"]),
                "sort_order": r["sort_order"]
            }
            for r in t_cursor.fetchall()
        ]
        return target

    def configure_target(self, req: DailyTargetConfigRequest) -> dict[str, Any]:
        """Configures daily study targets for a date."""
        target_date = req.target_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        existing = self.get_or_create_for_date(target_date)

        focus_json = json.dumps(req.focus_subjects)

        with self.db.transaction() as conn:
            if self._has_enhanced_columns(conn):
                conn.execute(
                    """
                    UPDATE daily_targets
                    SET target_count = ?,
                        target_duration_minutes = ?,
                        focus_subjects = ?,
                        notes = COALESCE(?, notes)
                    WHERE id = ?;
                    """,
                    (req.target_count, req.target_duration_minutes, focus_json, req.notes, existing["id"])
                )
            else:
                conn.execute(
                    "UPDATE daily_targets SET target_count = ? WHERE id = ?;",
                    (req.target_count, existing["id"])
                )

        return self.get_or_create_for_date(target_date)

    def add_task(
        self,
        target_date: str,
        title: str,
        subject_id: Optional[str] = None,
        topic_id: Optional[str] = None,
        activity_type: str = "practice",
        target_count: int = 1
    ) -> dict[str, Any]:
        """Adds a custom task to a daily target routine."""
        target = self.get_or_create_for_date(target_date)
        task_id = f"dtask_{uuid4().hex[:10]}"
        sort_order = len(target["tasks"]) + 1

        with self.db.transaction() as conn:
            cur = conn.execute("PRAGMA table_info(daily_target_tasks);")
            cols = {row[1] for row in cur.fetchall()}

            if "activity_type" in cols:
                conn.execute(
                    """
                    INSERT INTO daily_target_tasks (
                        id, daily_target_id, title, subject_id, topic_id,
                        activity_type, target_count, completed_count, is_completed, sort_order
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?);
                    """,
                    (task_id, target["id"], title, subject_id, topic_id, activity_type, target_count, sort_order)
                )
            else:
                conn.execute(
                    """
                    INSERT INTO daily_target_tasks (id, daily_target_id, title, is_completed, sort_order)
                    VALUES (?, ?, ?, 0, ?);
                    """,
                    (task_id, target["id"], title, sort_order)
                )

        return self.get_or_create_for_date(target_date)

    def update_task_status(self, task_id: str, is_completed: bool) -> bool:
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE daily_target_tasks SET is_completed = ? WHERE id = ?;",
                (1 if is_completed else 0, task_id)
            )
            return cursor.rowcount > 0

    def update_task_completed_count(self, task_id: str, completed_count: int) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute("PRAGMA table_info(daily_target_tasks);")
            cols = {row[1] for row in cur.fetchall()}
            if "completed_count" in cols:
                cursor = conn.execute(
                    "UPDATE daily_target_tasks SET completed_count = ? WHERE id = ?;",
                    (completed_count, task_id)
                )
                return cursor.rowcount > 0
            return True

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            cur = conn.execute("PRAGMA table_info(daily_target_tasks);")
            cols = {row[1] for row in cur.fetchall()}
            if "activity_type" in cols:
                cur = conn.execute(
                    "SELECT id, title, is_completed, sort_order, subject_id, topic_id, activity_type, target_count, completed_count FROM daily_target_tasks WHERE id = ?;",
                    (task_id,)
                )
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "id": row[0],
                    "title": row[1],
                    "is_completed": bool(row[2]),
                    "sort_order": row[3],
                    "subject_id": row[4],
                    "topic_id": row[5],
                    "activity_type": row[6],
                    "target_count": row[7],
                    "completed_count": row[8]
                }
            else:
                cur = conn.execute(
                    "SELECT id, title, is_completed, sort_order FROM daily_target_tasks WHERE id = ?;",
                    (task_id,)
                )
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "id": row[0],
                    "title": row[1],
                    "is_completed": bool(row[2]),
                    "sort_order": row[3],
                    "subject_id": None,
                    "topic_id": None,
                    "activity_type": "practice",
                    "target_count": 1,
                    "completed_count": 1 if bool(row[2]) else 0
                }

    def increment_completed_count(self, target_date: str, delta: int = 1) -> None:
        target = self.get_or_create_for_date(target_date)
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE daily_targets SET completed_count = completed_count + ? WHERE id = ?;",
                (delta, target["id"])
            )

    def get_recent_routines(self, days: int = 7) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        cur = conn.execute(
            "SELECT * FROM daily_targets ORDER BY target_date DESC LIMIT ?;",
            (days,)
        )
        rows = cur.fetchall()
        results = []
        for r in rows:
            target_date = r["target_date"]
            results.append(self.get_or_create_for_date(target_date))
        return results
